"""图片校验、烟火检测和标框。模型在第一次检测时加载。"""

import hashlib
import os
import threading
from functools import lru_cache
from io import BytesIO
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from filelock import FileLock
from PIL import Image, ImageDraw, ImageFont, ImageOps
from PIL.Image import open as open_image

MAX_BYTES = 10 * 1024 * 1024
MAX_PIXELS = 16_000_000
FORMATS = {'.jpg': 'JPEG', '.jpeg': 'JPEG', '.png': 'PNG'}
CLASSES = ('烟雾', '火焰')
COLORS = ('#007789', '#cf421e')
_model_lock = threading.Lock()


def decode_image(upload):
    fmt = FORMATS.get(Path(upload.name).suffix.lower())
    if not fmt:
        raise ValidationError('请选择 JPG 或 PNG 图片。')
    if upload.size > MAX_BYTES:
        raise ValidationError('图片不能超过 10 MB。')
    try:
        # 只启用文件名对应的解码器。先查像素数，再校验文件并完整解码。
        # 固定使用 Pillow 原生入口，避免模型库在识别失败时尝试安装其他解码器。
        with open_image(upload, formats=[fmt]) as header:
            if header.width * header.height > MAX_PIXELS:
                raise ValidationError('图片超过 1600 万像素，请缩小尺寸后再试。')
            if getattr(header, 'is_animated', False):
                raise ValidationError('请选择一张静态图片。')
            header.verify()
        upload.seek(0)
        with open_image(upload, formats=[fmt]) as image:
            image.load()
            return ImageOps.exif_transpose(image).convert('RGB')
    except (Image.DecompressionBombError, OSError, ValueError, SyntaxError) as exc:
        raise ValidationError('图片已损坏或格式不符，请另存为 JPG 或 PNG 后重试。') from exc


def inference_lock(timeout=-1):
    # 上传检测和摄像头分属不同进程。摄像头会用 timeout=0 跳过忙碌时的帧。
    return FileLock(settings.DETECTION_ROOT / '.jobs' / 'inference.lock', timeout=timeout)


def load_model(path):
    stat = path.stat()
    return _load_model(path, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size)


def fingerprint(path):
    with path.open('rb') as file:
        return hashlib.file_digest(file, 'sha256').hexdigest()


@lru_cache(maxsize=1)
def _load_model(path, modified_ns, changed_ns, size):
    # 文件被替换后，修改时间改变，缓存自动失效。
    os.environ.setdefault('YOLO_OFFLINE', 'true')
    os.environ.setdefault('YOLO_AUTOINSTALL', 'false')
    from ultralytics import YOLO

    version = fingerprint(path)
    model = YOLO(str(path), task='detect')
    return model, version


def load_fire_model(path):
    model, version = load_model(path)
    if model.task != 'detect' or model.names != {0: 'smoke', 1: 'fire'}:
        raise ValidationError('权重必须是烟雾和火焰两类的目标检测模型。')
    return model, version


def predict(image, path, threshold):
    # 单机 CPU 一次做一张图，避免并发访问同一预测器。
    with _model_lock:
        model, version = load_fire_model(path)
        result = model.predict(
            source=image, imgsz=640, conf=threshold, device='cpu', verbose=False, save=False,
        )[0]
        boxes = [
            {'class_id': int(cls), 'confidence': score, 'xyxy': xyxy}
            for cls, score, xyxy in zip(
                result.boxes.cls.tolist(), result.boxes.conf.tolist(), result.boxes.xyxy.tolist()
            )
        ]
    return version, boxes


def summarize(boxes):
    if not boxes:
        return '本次未检测到烟雾或火焰'
    ids = [box['class_id'] for box in boxes]
    return '，'.join(f'{name} {ids.count(i)} 处' for i, name in enumerate(CLASSES) if i in ids)


def draw_boxes(image, boxes):
    """在图片或视频帧上画框，编号对应页面的检测明细。"""
    draw = ImageDraw.Draw(image)
    size = max(14, min(48, round(max(image.size) / 48)))
    width = max(2, size // 7)
    try:
        font = ImageFont.truetype(os.environ.get('YOLOSYS_FONT', 'msyhbd.ttc'), size)
        names = CLASSES
    except OSError:
        font = ImageFont.load_default(size=size)
        names = ('Smoke', 'Fire')
    for index, box in enumerate(boxes, 1):
        cls = box['class_id']
        color = COLORS[cls]
        x1, y1, x2, y2 = [round(n) for n in box['xyxy']]
        draw.rectangle((x1, y1, x2, y2), outline=color, width=width)
        text = f"{index}  {names[cls]}  {box['confidence']:.1%}"
        left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
        w, h = right - left + 4 * width, bottom - top + 3 * width
        x = max(0, min(x1, image.width - w))
        y = y1 - h if y1 >= h else max(0, min(y1, image.height - h))
        draw.rectangle((x, y, x + w, y + h), fill=color)
        draw.text((x + 2 * width - left, y + width - top), text, font=font, fill='white')
    return image


def annotated_jpeg(image, boxes):
    draw_boxes(image, boxes)
    output = BytesIO()
    image.save(output, 'JPEG', quality=93, exif=b'', icc_profile=None)
    return output.getvalue()
