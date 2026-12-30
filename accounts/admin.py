from zoneinfo import ZoneInfo

from django import forms
from django.conf import settings
from django.contrib import admin
from django.contrib.admin.forms import AdminAuthenticationForm, AdminPasswordChangeForm
from django.contrib.admin.models import LogEntry
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, Q
from django.http import Http404, HttpResponseNotAllowed
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html

from detection import jobs
from detection.models import DetectionRecord, FireModel
from .models import User
from .views import LoginLimit

BEIJING = ZoneInfo('Asia/Shanghai')


class ManagerLogin(AdminAuthenticationForm):
    error_messages = {**AdminAuthenticationForm.error_messages, 'invalid_login': '请使用正确的超级管理员账号和密码。'}

    def confirm_login_allowed(self, user):
        if not user.is_manager:
            raise self.get_invalid_login_error()

    def clean(self):
        limit = LoginLimit(self.request)
        if limit.blocked():
            raise forms.ValidationError('登录失败次数过多，请在 5 分钟后重试。')
        try:
            data = super().clean()
        except forms.ValidationError:
            limit.failed()
            raise
        if self.get_user():
            limit.reset()
        return data


class ManagerPasswordChange(AdminPasswordChangeForm):
    def save(self, commit=True):
        user = super().save(commit=False)
        if commit:
            user.save(update_fields=['password'])
        return user


class ManagementSite(admin.AdminSite):
    site_header = f'{settings.SITE_NAME} 管理后台'
    site_title = settings.SITE_NAME
    index_title = '管理概览'
    index_template = 'admin/overview.html'
    site_url = '/dashboard/'
    login_form = ManagerLogin
    password_change_form = ManagerPasswordChange

    def has_permission(self, request):
        return request.user.is_authenticated and request.user.is_manager

    def index(self, request, extra_context=None):
        users = User.objects.filter(is_superuser=False)
        recent = self.get_log_entries(request)[:6]
        for entry in recent:
            entry.brief = entry.get_change_message().partition(' · SHA-256 ')[0]
        return super().index(request, {
            'accounts': users.aggregate(total=Count('pk'), banned=Count('pk', filter=Q(is_active=False))),
            'record_count': DetectionRecord.objects.count(),
            'current_model': FireModel.objects.get(pk=1),
            'recent': recent,
            **(extra_context or {}),
        })

    def get_app_list(self, request, app_label=None):
        apps = super().get_app_list(request, app_label)
        labels = {'accounts': '账号管理', 'detection': '检测管理', 'admin': '操作审计'}
        for app in apps:
            app['name'] = labels.get(app['app_label'], app['name'])
            for model in app['models']:
                if model['model'] is LogEntry:
                    model['name'] = '操作日志'
        return apps


# 独立注册后台入口，避免默认 UserAdmin 允许直接改密码、提权或删除用户。
site = ManagementSite()


class ReadOnlyAdmin(admin.ModelAdmin):
    actions = None
    list_per_page = 25

    def has_module_permission(self, request):
        return self.admin_site.has_permission(request)

    def has_view_permission(self, request, obj=None):
        return self.admin_site.has_permission(request)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def control_form(self, request, **context):
        return render(request, 'admin/control.html', {
            **self.admin_site.each_context(request), 'opts': self.opts, **context,
        })


class StatusForm(forms.Form):
    action = forms.ChoiceField(choices=[('ban', '封禁'), ('restore', '解封')], widget=forms.HiddenInput)
    version = forms.IntegerField(min_value=0, widget=forms.HiddenInput)
    reason = forms.CharField(label='操作原因', max_length=200, widget=forms.Textarea(attrs={'rows': 3}))


@admin.register(User, site=site)
class AccountAdmin(ReadOnlyAdmin):
    list_display = ('username', 'email', 'role', 'is_active', 'records', 'manage')
    list_display_links = None
    list_filter = ('is_active', 'is_superuser')
    search_fields = ('username', 'email')

    @admin.display(description='角色')
    def role(self, obj):
        return '超级管理员' if obj.is_superuser else '普通用户'

    @admin.display(description='检测记录')
    def records(self, obj):
        url = reverse('admin:detection_detectionrecord_changelist')
        return format_html('<a href="{}?owner__id__exact={}">查看记录</a>', url, obj.pk)

    @admin.display(description='账号操作')
    def manage(self, obj):
        if obj.is_superuser:
            return '受保护'
        return format_html('<a href="{}">{}</a>', reverse('admin:accounts_user_change', args=[obj.pk]),
                           '封禁账号' if obj.is_active else '解封账号')

    @transaction.atomic
    def change_view(self, request, object_id, form_url='', extra_context=None):
        if request.method not in ('GET', 'POST'):
            return HttpResponseNotAllowed(['GET', 'POST'])
        if not object_id.isdecimal() or len(object_id) > 19:
            raise Http404
        rows = User.objects.select_for_update() if request.method == 'POST' else User.objects
        target = rows.filter(pk=object_id).first()
        if not target:
            raise Http404
        if target.pk == request.user.pk or target.is_superuser:
            raise PermissionDenied
        action, label = ('ban', '封禁') if target.is_active else ('restore', '解封')
        form = StatusForm(request.POST if request.method == 'POST' else None,
                          initial={'action': action, 'version': target.session_version})
        if form.is_valid():
            data = form.cleaned_data
            if data['action'] != action or data['version'] != target.session_version:
                form.add_error(None, '账号状态已改变，请返回用户列表重新确认。')
            else:
                target.is_active = action == 'restore'
                target.session_version += 1
                target.save(update_fields=['is_active', 'session_version'])
                if not target.is_active:
                    jobs.cancel_for_user(target)
                self.log_change(request, target, f"{label}账号 · {data['reason']}")
                self.message_user(request, f'已{label}用户 {target.username}。')
                return redirect('admin:accounts_user_changelist')
        return self.control_form(
            request, title=f'{label}用户 {target.username}', form=form, submit=f'确认{label}',
            hint='封禁后旧会话立即失效，未完成的检测将被取消。' if target.is_active else '解封后用户需要重新登录。',
            back=reverse('admin:accounts_user_changelist'), danger=target.is_active,
        )


@admin.register(LogEntry, site=site)
class AuditAdmin(ReadOnlyAdmin):
    list_display = ('when', 'user', 'object_repr', 'change_message')
    list_display_links = None
    list_select_related = ('user',)
    search_fields = ('user__username', 'object_repr', 'change_message')
    list_filter = (('user', admin.RelatedOnlyFieldListFilter), ('content_type', admin.RelatedOnlyFieldListFilter))

    @admin.display(description='操作时间（北京）', ordering='action_time')
    def when(self, obj):
        return timezone.localtime(obj.action_time, BEIJING).strftime('%Y-%m-%d %H:%M:%S')
