from datetime import timedelta
from uuid import uuid4

from django.conf import settings
from django.db import models
from django.utils import timezone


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
