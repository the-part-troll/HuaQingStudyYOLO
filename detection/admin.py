import logging
from datetime import date, datetime, time, timedelta

from django import forms
from django.contrib import admin
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import Http404, HttpResponseNotAllowed
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone

from accounts.admin import BEIJING, ReadOnlyAdmin, site
from . import camera, images
from .models import FIRE_THRESHOLD_RANGE, DetectionRecord, FireModel

logger = logging.getLogger(__name__)


class DayFilter(admin.SimpleListFilter):
    title = '检测日期（北京）'
    parameter_name = 'day'
    template = 'admin/day_filter.html'

    def lookups(self, request, model_admin):
        self.params = [(key, value) for key, value in request.GET.items() if key not in ('day', 'p')]
        return ()

    def has_output(self):
        return True

    def queryset(self, request, queryset):
        if not self.value():
            return queryset
        try:
            start = datetime.combine(date.fromisoformat(self.value()), time.min, tzinfo=BEIJING)
            end = start + timedelta(days=1)
        except (ValueError, OverflowError):
            return queryset.none()
        return queryset.filter(started_at__gte=start, started_at__lt=end)


@admin.register(DetectionRecord, site=site)
class RecordAdmin(ReadOnlyAdmin):
    list_display = ('filename_label', 'username', 'start', 'kind_label', 'state', 'weight', 'result')
    list_select_related = ('owner',)
    list_filter = ('owner', DayFilter, 'kind', 'status')
    search_fields = ('owner__username', 'filename', 'summary')
    search_help_text = '可搜索用户名、文件名或检测摘要，点击文件名查看结果。'

    def get_queryset(self, request):
        return super().get_queryset(request).defer('boxes')

    def get_changelist_instance(self, request):
        listing = super().get_changelist_instance(request)
        labels = {'owner': '用户', 'kind': '检测类型', 'status': '处理状态'}
        for spec in listing.filter_specs:
            spec.title = labels.get(getattr(spec, 'field_path', None), spec.title)
        return listing

    def changelist_view(self, request, extra_context=None):
        camera.expire()
        return super().changelist_view(request, extra_context)

    @admin.display(description='查看结果', ordering='filename')
    def filename_label(self, obj):
        return obj.filename

    @admin.display(description='用户', ordering='owner__username')
    def username(self, obj):
        return obj.owner.username

    @admin.display(description='提交时间（北京）', ordering='started_at')
    def start(self, obj):
        return timezone.localtime(obj.started_at, BEIJING).strftime('%Y-%m-%d %H:%M:%S')

    @admin.display(description='类型', ordering='kind')
    def kind_label(self, obj):
        return obj.get_kind_display()

    @admin.display(description='状态', ordering='status')
    def state(self, obj):
        return obj.status_label

    @admin.display(description='模型', ordering='weight_name')
    def weight(self, obj):
        return obj.weight_name

    @admin.display(description='检测摘要')
    def result(self, obj):
        return obj.summary or '—'

    def change_view(self, request, object_id, form_url='', extra_context=None):
        if request.method != 'GET':
            return HttpResponseNotAllowed(['GET'])
        record = self.get_object(request, object_id)
        if not record:
            raise Http404
        return redirect('detection_detail', pk=record.pk)


class ModelForm(forms.Form):
    code = forms.ChoiceField(label='新任务使用的模型', choices=FireModel.Choice.choices, widget=forms.RadioSelect)
    threshold_percent = forms.TypedChoiceField(
        label='置信度阈值', coerce=int,
        choices=[(n, f'{n}%') for n in range(FIRE_THRESHOLD_RANGE[0], FIRE_THRESHOLD_RANGE[1] + 1)],
        help_text='可选 23%～35%。调低会保留更多检测框，调高会过滤更多低分框。',
        error_messages={'invalid_choice': '请选择 23 到 35 之间的整数百分比。'},
    )
    previous = forms.CharField(widget=forms.HiddenInput)
    digest = None

    def clean(self):
        data = super().clean()
        if self.errors:
            return data
        if data['previous'] != self.initial['previous']:
            raise ValidationError('模型配置已更新，请刷新页面后重试。')
        # 单独调整阈值无需重新加载权重。原样提交仍可用于重新验证本地文件。
        if self.changed_data == ['threshold_percent']:
            return data
        code = data['code']
        path = FireModel.path_for(f'{code}.pt')
        if not path.is_file():
            raise ValidationError(f'找不到 {path.name}，当前设置未改变。')
        try:
            _, self.digest = images.load_fire_model(path)
        except ValidationError:
            raise
        except Exception as exc:
            logger.warning('无法加载 %s', path.name, exc_info=True)
            raise ValidationError('模型加载失败，请检查权重文件。当前设置未改变。') from exc
        return data


@admin.register(FireModel, site=site)
class FireModelAdmin(ReadOnlyAdmin):
    def changelist_view(self, request, extra_context=None):
        return self.change_view(request, '1')

    def change_view(self, request, object_id, form_url='', extra_context=None):
        if object_id != '1':
            raise Http404
        if request.method not in ('GET', 'POST'):
            return HttpResponseNotAllowed(['GET', 'POST'])
        config = FireModel.objects.get(pk=1)
        form = ModelForm(request.POST if request.method == 'POST' else None, initial={
            'code': config.code, 'threshold_percent': config.threshold_percent, 'previous': config.version,
        })
        # 先试加载，避免加载模型期间阻塞新任务。只在提交配置和日志时持有行锁。
        if form.is_valid():
            try:
                updated = self.switch(request, form)
            except ValidationError as exc:
                form.add_error(None, exc)
            else:
                self.message_user(request, f'设置已保存，新上传任务使用 {updated.description}。')
                return redirect('admin:detection_firemodel_changelist')
        return self.control_form(
            request, title='火灾模型', form=form, submit='验证并应用', back=reverse('admin:index'),
            hint=f'当前使用 {config.description}。设置只影响新提交的图片和视频，既有任务与摄像头不受影响。',
            fingerprint=config.sha256,
        )

    @transaction.atomic
    def switch(self, request, form):
        current = FireModel.objects.select_for_update().get(pk=1)
        if form.cleaned_data['previous'] != current.version:
            raise ValidationError('模型配置已更新，请刷新页面后重试。')
        before = current.description
        current.threshold_percent = form.cleaned_data['threshold_percent']
        fields = ['threshold_percent']
        if form.digest is not None:
            current.code = form.cleaned_data['code']
            try:
                if images.fingerprint(current.path) != form.digest:
                    raise ValidationError('验证过程中权重文件发生变化，请重新验证。')
            except OSError as exc:
                raise ValidationError('权重文件不可用，当前设置未改变。') from exc
            current.sha256 = form.digest
            fields += ['code', 'sha256']
        current.save(update_fields=fields)
        message = f'{before} → {current.description}'
        if current.sha256:
            message += f' · SHA-256 {current.sha256}'
        self.log_change(request, current, message)
        return current
