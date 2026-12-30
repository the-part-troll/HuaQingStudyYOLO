"""摄像头只处理当前 JPEG，数据库每次开启只新增一条摘要。"""

import logging
from datetime import timedelta
from io import BytesIO

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_safe
from filelock import Timeout
from PIL import Image

from accounts.models import User
from . import images
from .models import DetectionRecord as Record

logger = logging.getLogger(__name__)
IDLE = timedelta(seconds=30)
INTERVAL = timedelta(milliseconds=500)
MAX_BYTES = 512 * 1024
# yolo26m.pt 的 COCO 类别顺序。翻译仅用于展示，识别结果由模型提供。
LABELS = (
    '人 自行车 汽车 摩托车 飞机 公交车 火车 卡车 船 交通灯 '
    '消防栓 停车标志 停车计时器 长椅 鸟 猫 狗 马 羊 牛 '
    '大象 熊 斑马 长颈鹿 背包 雨伞 手提包 领带 行李箱 飞盘 '
    '双板滑雪板 单板滑雪板 球 风筝 棒球棒 棒球手套 滑板 冲浪板 网球拍 瓶子 '
    '酒杯 杯子 叉子 餐刀 勺子 碗 香蕉 苹果 三明治 橙子 '
    '西兰花 胡萝卜 热狗 披萨 甜甜圈 蛋糕 椅子 沙发 盆栽 床 '
    '餐桌 马桶 电视 笔记本电脑 鼠标 遥控器 键盘 手机 微波炉 烤箱 '
    '烤面包机 水槽 冰箱 书 时钟 花瓶 剪刀 玩具熊 吹风机 牙刷'
).split()


def predict(image, threshold):
    model, version = images.load_model(settings.CAMERA_WEIGHTS)
    if len(model.names) != len(LABELS) or model.names.get(0) != 'person':
        raise ValueError('通用检测权重与 COCO 类别不匹配')
    try:
        result = model.predict(source=image, imgsz=512, conf=threshold, device='cpu',
                               verbose=False, save=False, save_txt=False)[0]
        boxes = [
            {'label': LABELS[int(cls)], 'confidence': score, 'xyxy': coords}
            for cls, score, coords in zip(result.boxes.cls.tolist(), result.boxes.conf.tolist(),
                                          result.boxes.xyxyn.tolist())
        ]
        return version, boxes
    finally:
        # 复用模型时释放预测器对上一帧的引用。
        if model.predictor is not None:
            model.predictor.dataset = model.predictor.batch = model.predictor.results = None


def _sessions(user=None):
    rows = Record.objects.filter(kind=Record.Kind.CAMERA)
    return rows.filter(owner=user) if user is not None else rows


def _finish(record, *, timeout=False, error=''):
    end = record.updated_at if timeout else timezone.now()
    seconds = max(0, int((end - record.started_at).total_seconds()))
    duration = f'{seconds // 3600:02d}:{seconds // 60 % 60:02d}:{seconds % 60:02d}'
    result = f'识别到 {len(record.boxes)} 类物体' if record.boxes else '未检测到物体'
    if not record.weight_sha256:
        result = '未完成有效检测'
    reason = ' · 超时结束' if timeout else f' · {error}' if error else ''
    # 与晚到的帧、重复的停止请求互斥。超时时长截至最后一次收到画面。
    _sessions().filter(pk=record.pk, status=Record.Status.RUNNING, updated_at=record.updated_at).update(
        status=Record.Status.FAILED if error else Record.Status.DONE,
        finished_at=end, summary=f'{duration} · {result}{reason}',
    )


def expire(user=None):
    for record in _sessions(user).filter(status=Record.Status.RUNNING, updated_at__lt=timezone.now() - IDLE):
        _finish(record, timeout=True)


def cancel_for_user(user):
    for record in _sessions(user).select_for_update().filter(status=Record.Status.RUNNING):
        _finish(record, error='账号已停用')


@never_cache
@login_required
@require_safe
def page(request):
    return render(request, 'detection/camera.html', {
        'model_name': settings.CAMERA_WEIGHTS.name,
        'threshold': round(settings.CAMERA_CONFIDENCE * 100),
        'classes': len(LABELS),
    })


@never_cache
@login_required
@require_POST
@transaction.atomic
def start(request):
    if not settings.CAMERA_WEIGHTS.is_file():
        return JsonResponse({'error': '通用检测模型不可用，请检查 yolo26m.pt。'}, status=503)
    owner = User.objects.select_for_update().get(pk=request.user.pk)
    if not owner.is_active or owner.session_version != request.user.session_version:
        return JsonResponse({'error': '账号状态已改变，请重新登录。'}, status=403)
    expire(request.user)
    if _sessions(request.user).filter(status=Record.Status.RUNNING).exists():
        return JsonResponse({'error': '此账号已有摄像头在运行。请先停止，断线后可等 30 秒再试。'}, status=409)
    now = timezone.now()
    record = Record.objects.create(
        owner=request.user, kind=Record.Kind.CAMERA, filename='摄像头识别',
        weight_name=settings.CAMERA_WEIGHTS.name, threshold=settings.CAMERA_CONFIDENCE,
        status=Record.Status.RUNNING, started_at=now, updated_at=now,
    )
    return JsonResponse({
        'frame': reverse('camera_frame', args=[record.pk]),
        'stop': reverse('camera_stop', args=[record.pk]),
        'detail': reverse('detection_detail', args=[record.pk]),
    }, status=201)


def _read_frame(request):
    # 使用原始 JPEG 请求体，避免多部分上传器创建临时文件。
    if request.content_type != 'image/jpeg' or not 0 < int(request.META.get('CONTENT_LENGTH') or 0) <= MAX_BYTES:
        raise ValueError
    with Image.open(BytesIO(request.body), formats=['JPEG']) as image:
        if max(image.size) > 640:
            raise ValueError
        return image.convert('RGB')


@transaction.atomic
def _save_peaks(live, version, boxes):
    # 推理不占用数据库行锁。停止和写入共用这把行锁，晚到的结果不会改写摘要。
    record = live.select_for_update().first()
    if not record or not record.owner.is_active:
        return False
    if record.weight_sha256 and record.weight_sha256 != version:
        raise ValueError('检测期间模型发生变化')
    peaks = {item['label']: item['confidence'] for item in record.boxes}
    for box in boxes:
        label = box['label']
        peaks[label] = max(peaks.get(label, 0), box['confidence'])
    summary = [{'label': label, 'confidence': score} for label, score in peaks.items()]
    if record.boxes != summary or not record.weight_sha256:
        record.boxes = summary
        record.weight_sha256 = version
        record.save(update_fields=['boxes', 'weight_sha256'])
    return True


@never_cache
@login_required
@require_POST
def frame(request, pk):
    record = get_object_or_404(_sessions(request.user), pk=pk)
    now = timezone.now()
    ended = JsonResponse({'error': '本次检测已结束，请重新开启摄像头。'}, status=409)
    if record.status != Record.Status.RUNNING:
        return ended
    if now - record.updated_at > IDLE:
        _finish(record, timeout=True)
        return ended
    if record.updated_at != record.started_at and now - record.updated_at < INTERVAL:
        return JsonResponse({'skip': True}, status=429)
    try:
        image = _read_frame(request)
    except (ValueError, OSError, Image.DecompressionBombError):
        return JsonResponse({'error': '无法读取摄像头画面，请重新开启。'}, status=400)

    live = _sessions(request.user).filter(pk=pk, status=Record.Status.RUNNING)
    try:
        # 忙碌也算在线。跨进程锁不可用时直接丢帧，不进入上传队列。
        if not live.filter(updated_at=record.updated_at).update(updated_at=now):
            return ended
        with images.inference_lock(timeout=0):
            version, boxes = predict(image, record.threshold)
            if not _save_peaks(live, version, boxes):
                # 用户可能在推理期间点击了停止。正常丢弃这帧，不返回过期的检测框。
                return JsonResponse({'stopped': True})
    except Timeout:
        return JsonResponse({'busy': True})
    except Exception:
        logger.exception('摄像头识别失败，记录编号 %s', record.pk)
        record.refresh_from_db()
        _finish(record, error='检测异常')
        return JsonResponse({'error': '识别失败，已关闭摄像头，请稍后重试。'}, status=503)
    finally:
        image.close()
    return JsonResponse({'boxes': boxes})


@never_cache
@login_required
@require_POST
@transaction.atomic
def stop(request, pk):
    record = get_object_or_404(_sessions(request.user).select_for_update(), pk=pk)
    if record.status == Record.Status.RUNNING:
        _finish(record, timeout=timezone.now() - record.updated_at > IDLE)
    return JsonResponse({'stopped': True})
