"""用 PyAV 读取 MP4 时间戳，逐帧生成无声标框预览。"""

from fractions import Fraction
from math import ceil, isfinite

import av
from django.core.exceptions import ValidationError
from PIL import Image

from . import images

MAX_BYTES = 50 * 1024 * 1024
MAX_SECONDS = 60
SAMPLE_FPS = 3


def _check_size(width, height):
    if min(width, height) < 1 or max(width, height) > 1920 or min(width, height) > 1080:
        raise ValidationError('视频分辨率不能超过 1920 × 1080，竖屏也可上传。')


def _open(source):
    # 只读取上传的本地容器，不允许 MOV/MP4 引用外部媒体。
    return av.open(source, format='mov', options={'enable_drefs': '0', 'use_absolute_path': '0'})


def _info(container):
    brand = container.metadata.get('major_brand', '')
    if not brand.startswith(('iso', 'mp4', 'avc1', 'M4V ', 'dash', 'MSNV', 'F4V ')):
        raise ValidationError('文件内容不是受支持的 MP4 视频。')
    if not container.streams.video:
        raise ValidationError('MP4 中没有可用的视频画面。')
    stream = container.streams.video[0]
    _check_size(stream.codec_context.width, stream.codec_context.height)
    duration = float(stream.duration * stream.time_base) if stream.duration else 0
    total = (container.duration or 0) / av.time_base
    if max(total, duration) > MAX_SECONDS:
        raise ValidationError('视频时长不能超过 60 秒。')
    duration = duration or total
    if not isfinite(duration) or duration <= 0:
        raise ValidationError('无法确定视频时长，请重新导出 MP4。')
    stream.codec_context.thread_count = 2
    return stream, duration


def validate_video(upload):
    if upload.size > MAX_BYTES:
        raise ValidationError('视频不能超过 50 MB。')
    try:
        if upload.read(12)[4:8] != b'ftyp':
            raise ValidationError('请选择真实的 MP4 视频，仅修改文件名无法转换格式。')
        upload.seek(0)
        with _open(upload) as container:
            stream, _ = _info(container)
            frame = next(container.decode(stream))
            _check_size(frame.width, frame.height)
            if frame.is_corrupt:
                raise ValidationError('视频首帧已损坏，请重新导出 MP4。')
    except (av.FFmpegError, OSError, ValueError, StopIteration) as exc:
        raise ValidationError('视频无法解码，请检查文件或转为 H.264 编码的 MP4。') from exc
    finally:
        upload.seek(0)


def _samples(container, stream, duration):
    """按播放时间取样。可变帧率视频不能简单地每隔固定帧数取一帧。"""
    first = previous = None
    index = 0
    count = ceil(duration * SAMPLE_FPS)
    decoded = 0
    for frame in container.decode(stream):
        _check_size(frame.width, frame.height)
        if frame.time is None or frame.is_corrupt:
            raise ValidationError('视频帧已损坏或缺少时间戳。')
        decoded += 1
        if first is None:
            first = frame.time
        elapsed = frame.time - first
        if elapsed < 0 or elapsed >= MAX_SECONDS:
            raise ValidationError('视频实际时间戳超出 60 秒限制。')
        if previous is not None:
            if frame.time < previous.time or (frame.width, frame.height) != (previous.width, previous.height):
                raise ValidationError('视频时间戳或分辨率异常。')
            while index < count and index / SAMPLE_FPS < elapsed - 1e-6:
                yield index, previous
                index += 1
        previous = frame
    if previous is None or (stream.frames and decoded < stream.frames):
        raise ValidationError('视频不完整，无法生成预览。')
    while index < count:
        yield index, previous
        index += 1


def _upright(frame):
    image = frame.to_image()
    rotation = frame.rotation % 360
    if rotation:
        image = image.rotate(rotation, expand=True)
    # 浏览器通用的 4:2:0 格式要求宽高均为偶数。
    if image.width % 2 or image.height % 2:
        padded = Image.new('RGB', (image.width + image.width % 2, image.height + image.height % 2))
        padded.paste(image)
        return padded
    return image


def process(source, destination, weights, threshold, progress):
    hits = []
    version = None
    previous = encoder = None
    try:
        with _open(str(source)) as container, av.open(
            str(destination), 'w', format='mp4', options={'movflags': '+faststart'},
        ) as output:
            stream, duration = _info(container)
            count = ceil(duration * SAMPLE_FPS)
            for i, frame in _samples(container, stream, duration):
                if frame is not previous:
                    image = _upright(frame)
                    digest, boxes = images.predict(image, weights, threshold)
                    if version and digest != version:
                        raise ValidationError('检测期间模型文件发生变化，请重新提交。')
                    version = digest
                    images.draw_boxes(image, boxes)
                    previous = frame
                if encoder is None:
                    encoder = output.add_stream('libx264', rate=SAMPLE_FPS)
                    codec = encoder.codec_context
                    codec.width, codec.height = image.size
                    codec.pix_fmt = 'yuv420p'
                    codec.options = {'preset': 'veryfast', 'crf': '22'}
                    codec.thread_count = 2
                if boxes:
                    hits.append({'time': round(i / SAMPLE_FPS, 3), 'boxes': boxes})
                annotated = av.VideoFrame.from_image(image)
                annotated.pts = i
                annotated.time_base = Fraction(1, SAMPLE_FPS)
                for packet in encoder.encode(annotated):
                    output.mux(packet)
                progress((i + 1) * 99 // count)
            for packet in encoder.encode():
                output.mux(packet)
    except av.FFmpegError as exc:
        raise ValidationError('视频解码或编码失败，请检查原视频并重新提交。') from exc
    summary = f'抽检 {count} 帧，{len(hits)} 个命中时间点' if hits else f'抽检 {count} 帧，未检测到烟雾或火焰'
    return version, hits, summary
