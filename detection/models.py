from datetime import timedelta
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

FIRE_THRESHOLD_RANGE = (23, 35)


class DetectionRecord(models.Model):
    class Kind(models.TextChoices):
        IMAGE = 'image', '图片'
        VIDEO = 'video', '视频'
        CAMERA = 'camera', '摄像头'

    class Status(models.TextChoices):
        QUEUED = 'queued', '排队中'
        RUNNING = 'running', '处理中'
        INTERRUPTED = 'paused', '已中断'
        DONE = 'done', '已完成'
        FAILED = 'failed', '失败'

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='detections')
    kind = models.CharField(max_length=10, choices=Kind, default=Kind.IMAGE)
    status = models.CharField(max_length=10, choices=Status, default=Status.QUEUED)
    progress = models.PositiveSmallIntegerField(default=0)
    updated_at = models.DateTimeField(default=timezone.now)
    attempt = models.PositiveIntegerField(default=0)
    filename = models.CharField(max_length=255)
    started_at = models.DateTimeField(default=timezone.now)
    finished_at = models.DateTimeField(null=True)
    weight_name = models.CharField(max_length=80)
    weight_sha256 = models.CharField(max_length=64, blank=True)
    threshold = models.FloatField()
    summary = models.CharField(max_length=160, blank=True)
    # 图片逐框保存，视频按命中时间分组。摄像头只存每类的名称和最高置信度。
    boxes = models.JSONField(default=list)
    result_name = models.CharField(max_length=100, blank=True)

    class Meta:
        verbose_name = verbose_name_plural = '检测记录'
        ordering = ['-started_at', '-id']
        indexes = [
            models.Index(fields=['owner', '-started_at']),
            models.Index(fields=['status', 'started_at']),
        ]

    @property
    def pending(self):
        return self.status in (self.Status.QUEUED, self.Status.RUNNING)

    @property
    def is_camera(self):
        return self.kind == self.Kind.CAMERA

    @property
    def status_label(self):
        return '识别中' if self.is_camera and self.pending else self.get_status_display()

    @property
    def result_expired(self):
        return bool(not self.is_camera and self.finished_at and self.finished_at <= timezone.now() - timedelta(days=7))


class FireModel(models.Model):
    class Choice(models.TextChoices):
        BEST = 'best', 'best.pt'
        LAST = 'last', 'last.pt'

    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    code = models.CharField('火灾模型', max_length=4, choices=Choice.choices, default=Choice.BEST)
    sha256 = models.CharField(max_length=64, blank=True, editable=False)
    threshold_percent = models.PositiveSmallIntegerField('置信度阈值（%）', default=30)

    class Meta:
        verbose_name = verbose_name_plural = '火灾模型'
        constraints = [
            models.CheckConstraint(condition=models.Q(id=1, code__in=['best', 'last']), name='one_fire_model'),
            models.CheckConstraint(
                condition=models.Q(threshold_percent__range=FIRE_THRESHOLD_RANGE), name='fire_threshold_range',
            ),
        ]

    def __str__(self):
        return '图片与视频烟火检测'

    @property
    def version(self):
        return f'{self.code}-{self.sha256}-{self.threshold_percent}'

    @property
    def description(self):
        return f'{self.get_code_display()}（阈值 {self.threshold_percent}%）'

    @classmethod
    def path_for(cls, filename):
        # 路径只来自服务器白名单。历史任务也不能提供任意文件路径。
        if filename not in [f'{value}.pt' for value in cls.Choice.values]:
            raise ValidationError('只能选择 best.pt 或 last.pt。')
        return settings.FIRE_WEIGHTS.with_name(filename)

    @property
    def path(self):
        return self.path_for(f'{self.code}.pt')
