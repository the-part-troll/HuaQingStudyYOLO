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
        RUNNING = 'running', '处理中'
        DONE = 'done', '已完成'
        FAILED = 'failed', '失败'

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='detections')
    kind = models.CharField(max_length=10, choices=Kind, default=Kind.IMAGE)
    status = models.CharField(max_length=10, choices=Status, default=Status.RUNNING)
    filename = models.CharField(max_length=255)
    started_at = models.DateTimeField(default=timezone.now)
    finished_at = models.DateTimeField(null=True)
    weight_name = models.CharField(max_length=80)
    weight_sha256 = models.CharField(max_length=64, blank=True)
    threshold = models.FloatField()
    summary = models.CharField(max_length=160, blank=True)
    # 每个框保存类别编号、置信度和原图像素坐标 [x1, y1, x2, y2]。
    boxes = models.JSONField(default=list)
    result_name = models.CharField(max_length=100, blank=True)

    class Meta:
        ordering = ['-started_at', '-id']
        indexes = [models.Index(fields=['owner', '-started_at'])]
