"""单机 MySQL 任务队列。网页负责提交，检测进程领取任务并发布私有结果。"""

import logging
import shutil
from datetime import timedelta
from pathlib import PureWindowsPath
from time import monotonic

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files import File
from django.db import transaction
from django.utils import timezone

from accounts.models import User
from . import camera, images, videos
from .models import DetectionRecord as Record, FireModel

logger = logging.getLogger(__name__)
Status = Record.Status
MAX_PENDING = 3
RESERVE = 256 * 1024 * 1024
TIMEOUT = timedelta(minutes=3)
RETRY_WINDOW = timedelta(hours=1)


def pending_dir():
    directory = settings.DETECTION_ROOT / '.jobs'
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def source_path(record):
    return pending_dir() / f'{record.pk.hex}.input'


def database_error():
    return settings.DETECTION_ROOT / '.jobs' / 'database.error'


def check_space(size):
    if shutil.disk_usage(pending_dir()).free < size + RESERVE:
        raise ValidationError('检测磁盘可用空间不足，请释放空间后再试。')


def _check_limit(user):
    # 同一账号同时提交时，先锁用户行，再检查待处理数量。
    owner = User.objects.select_for_update().get(pk=user.pk)
    if not owner.is_active or owner.session_version != user.session_version:
        raise ValidationError('账号状态已改变，请重新登录。')
    uploads = user.detections.exclude(kind=Record.Kind.CAMERA)
    if uploads.filter(status__in=[Status.QUEUED, Status.RUNNING]).count() >= MAX_PENDING:
        raise ValidationError(f'最多可同时提交 {MAX_PENDING} 个任务，请等待已有任务完成。')


def submit(user, upload):
    kind = Record.Kind.VIDEO if upload.name.lower().endswith('.mp4') else Record.Kind.IMAGE
    check_space(upload.size)
    if kind == Record.Kind.VIDEO:
        videos.validate_video(upload)
    else:
        images.decode_image(upload).close()
    record = Record(owner=user, kind=kind, filename=PureWindowsPath(upload.name).name[:255])
    source = source_path(record)
    try:
        with transaction.atomic():
            _check_limit(user)
            with source.open('xb') as target:
                for chunk in upload.chunks():
                    target.write(chunk)
            # 提交时同时固定模型和阈值，排队与重试期间沿用这份配置。
            config = FireModel.objects.select_for_update().get(pk=1)
            record.weight_name = config.path.name
            record.threshold = config.threshold_percent / 100
            try:
                record.weight_sha256 = images.fingerprint(config.path)
            except OSError as exc:
                raise ValidationError('检测模型不可用，请联系管理员。') from exc
            if config.sha256 and config.sha256 != record.weight_sha256:
                raise ValidationError('模型文件已变化，请联系管理员重新验证。')
            record.save(force_insert=True)
    except Exception:
        source.unlink(missing_ok=True)
        raise
    return record


def mark_interrupted():
    now = timezone.now()
    Record.objects.exclude(kind=Record.Kind.CAMERA).filter(status=Status.RUNNING, updated_at__lt=now - TIMEOUT).update(
        status=Status.INTERRUPTED, summary='处理进程中断，可在一小时内重试。', updated_at=now,
    )


def cancel_for_user(user):
    """在封号事务中取消待处理任务，正在推理的进程无法再发布结果。"""
    now = timezone.now()
    uploads = user.detections.exclude(kind=Record.Kind.CAMERA)
    uploads.filter(status__in=[Status.QUEUED, Status.RUNNING, Status.INTERRUPTED]).update(
        status=Status.FAILED, summary='账号已停用，检测已取消。', finished_at=now, updated_at=now,
    )
    camera.cancel_for_user(user)


@transaction.atomic
def retry(user, pk):
    _check_limit(user)
    record = user.detections.exclude(kind=Record.Kind.CAMERA).select_for_update().get(pk=pk)
    if record.status != Status.INTERRUPTED:
        return
    if record.updated_at <= timezone.now() - RETRY_WINDOW or not source_path(record).is_file():
        raise ValidationError('重试期限已过或原文件不可用，请重新上传。')
    check_space(0)
    record.status = Status.QUEUED
    record.progress = 0
    record.summary = ''
    record.updated_at = timezone.now()
    record.save(update_fields=['status', 'progress', 'summary', 'updated_at'])


@transaction.atomic
def _claim():
    queued = Record.objects.exclude(kind=Record.Kind.CAMERA).filter(status=Status.QUEUED)
    record = queued.select_for_update().order_by('started_at', 'pk').first()
    if record:
        record.status = Status.RUNNING
        record.progress = 1
        record.attempt += 1
        record.updated_at = timezone.now()
        record.save(update_fields=['status', 'progress', 'attempt', 'updated_at'])
    return record


class Superseded(Exception):
    """任务已中断或被重新领取，旧进程不能再发布结果。"""


def run_next():
    record = _claim()
    if not record:
        return False
    with images.inference_lock():
        _process(record)
    return True


def _process(record):
    source = source_path(record)
    video = record.kind == Record.Kind.VIDEO
    name = f'{record.pk.hex}-{record.attempt}' + ('.mp4' if video else '.jpg')
    output = settings.DETECTION_ROOT / name
    active = Record.objects.filter(pk=record.pk, status=Status.RUNNING, attempt=record.attempt)
    last_update = monotonic()
    published = finished = False

    def progress(percent):
        nonlocal last_update
        if monotonic() - last_update < 1:
            return
        check_space(0)
        if not active.update(progress=max(1, percent), updated_at=timezone.now()):
            raise Superseded
        last_update = monotonic()

    try:
        check_space(0)
        if not record.owner.is_active or not active.exists():
            raise ValidationError('账号不可用，已取消检测。')
        weights = FireModel.path_for(record.weight_name)
        if not weights.is_file():
            raise ValidationError('检测模型不可用，请检查权重文件。')
        if record.weight_sha256 and images.fingerprint(weights) != record.weight_sha256:
            raise ValidationError('提交时的权重文件已变化，请重新提交。')
        if not source.is_file():
            raise ValidationError('上传文件不可用，请重新提交。')
        if video:
            version, boxes, summary = videos.process(source, output, weights, record.threshold, progress)
        else:
            with source.open('rb') as file:
                image = images.decode_image(File(file, name=record.filename))
            version, boxes = images.predict(image, weights, record.threshold)
            summary = images.summarize(boxes)
            output.write_bytes(images.annotated_jpeg(image, boxes))

        if record.weight_sha256 and version != record.weight_sha256:
            raise ValidationError('推理所用的模型版本与提交时不符，请重新提交。')
        with transaction.atomic():
            if not User.objects.select_for_update().get(pk=record.owner_id).is_active:
                raise ValidationError('账号不可用，已取消检测。')
            now = timezone.now()
            published = finished = active.update(
                status=Status.DONE, progress=100, summary=summary, boxes=boxes,
                result_name=name, weight_sha256=version, finished_at=now, updated_at=now,
            )
    except Superseded:
        pass
    except Exception as exc:
        if isinstance(exc, ValidationError):
            message = exc.messages[0]
        else:
            logger.exception('检测任务失败，记录编号 %s', record.pk)
            message = f'{record.get_kind_display()}处理失败，请稍后重试。'
        now = timezone.now()
        finished = active.update(status=Status.FAILED, summary=message, finished_at=now, updated_at=now)
    finally:
        if not published:
            output.unlink(missing_ok=True)
        if finished or Record.objects.filter(pk=record.pk, status=Status.FAILED).exists():
            source.unlink(missing_ok=True)


def cleanup():
    """由检测进程定期调用。只处理私有目录中的任务原件和生成的结果。"""
    now = timezone.now()
    camera.expire()
    mark_interrupted()
    stale = Record.objects.filter(status=Status.INTERRUPTED, updated_at__lte=now - RETRY_WINDOW)
    stale.update(status=Status.FAILED, summary='任务中断后已超时，请重新上传。', finished_at=now, updated_at=now)

    # 进程意外退出可能留下尚未发布的输出或尚未来得及删除的原件。
    root = settings.DETECTION_ROOT
    for path in pending_dir().glob('*.input'):
        if len(path.stem) != 32 or not all(ch in '0123456789abcdef' for ch in path.stem):
            continue
        job = Record.objects.filter(pk=path.stem).only('status', 'attempt').first()
        if job and job.status == Status.RUNNING:
            continue
        if not job and now.timestamp() - path.stat().st_mtime < 3600:
            continue
        if not job or job.status in (Status.FAILED, Status.DONE):
            path.unlink(missing_ok=True)
        if job and job.status != Status.DONE:
            for ext in ('jpg', 'mp4'):
                (root / f'{path.stem}-{job.attempt}.{ext}').unlink(missing_ok=True)

    old = Record.objects.filter(status__in=(Status.DONE, Status.FAILED))
    for record in old.filter(finished_at__lte=now - timedelta(days=7)).exclude(result_name='').only('result_name'):
        if PureWindowsPath(record.result_name).name != record.result_name:
            continue
        (root / record.result_name).unlink(missing_ok=True)
        Record.objects.filter(pk=record.pk).update(result_name='')
    old.filter(finished_at__lte=now - timedelta(days=30), result_name='').delete()
