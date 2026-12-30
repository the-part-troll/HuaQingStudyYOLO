import re
from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.files.storage import FileSystemStorage
from django.core.paginator import Paginator
from django.http import FileResponse, Http404, HttpResponse, JsonResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.http import content_disposition_header
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from . import camera, images, jobs
from .models import DetectionRecord, FireModel


def _readable(user):
    # 管理员共享只读的结果展示。个人列表和重试操作仍只针对本人。
    return DetectionRecord.objects.all() if user.is_manager else user.detections.all()


@never_cache
@login_required
@require_http_methods(['GET', 'POST'])
def dashboard(request):
    config = FireModel.objects.get(pk=1)
    context = {
        'model_name': config.get_code_display(),
        'threshold': config.threshold_percent,
    }
    if jobs.database_error().exists():
        context['error'] = '检测队列暂时无法读写数据库，请检查检测表权限，恢复后刷新本页。'
        context['unavailable'] = True
        return render(request, 'detection/dashboard.html', context, status=503)
    if request.method == 'POST':
        uploads = [file for key in ('media', 'image', 'video') for file in request.FILES.getlist(key)]
        if len(uploads) != 1 or len(request.FILES) != 1:
            context['error'] = '每次请选择一张图片或一段 MP4 视频。'
        else:
            try:
                record = jobs.submit(request.user, uploads[0])
            except ValidationError as error:
                context['error'] = error.messages[0]
            except OSError:
                context['error'] = '无法保存上传文件，请检查磁盘空间。'
            else:
                return redirect('detection_detail', pk=record.pk)
    return render(request, 'detection/dashboard.html', context, status=400 if 'error' in context else 200)


@never_cache
@login_required
@require_safe
def records(request):
    camera.expire(request.user)
    queryset = request.user.detections.defer('boxes')
    kind = request.GET.get('kind', '')
    if kind in DetectionRecord.Kind.values:
        queryset = queryset.filter(kind=kind)
    else:
        kind = ''
    status = request.GET.get('status', '')
    if status in DetectionRecord.Status.values:
        queryset = queryset.filter(status=status)
    else:
        status = ''
    page = Paginator(queryset, 8).get_page(request.GET.get('page'))
    return render(request, 'detection/records.html', {
        'page': page, 'kind': kind, 'status': status,
        'kinds': DetectionRecord.Kind.choices, 'statuses': DetectionRecord.Status.choices,
    })


def _rows(boxes):
    return [
        {'label': images.CLASSES[box['class_id']], 'id': box['class_id'],
         'score': f"{box['confidence']:.1%}", 'xyxy': [round(n) for n in box['xyxy']]}
        for box in boxes
    ]


@never_cache
@login_required
@require_safe
def detail(request, pk):
    record = get_object_or_404(_readable(request.user).select_related('owner'), pk=pk)
    if record.is_camera:
        if record.pending:
            camera.expire(record.owner)
            record.refresh_from_db()
        peaks = sorted(record.boxes, key=lambda item: -item['confidence'])
        return render(request, 'detection/detail.html', {
            'record': record, 'threshold': round(record.threshold * 100),
            'peaks': [{'label': item['label'], 'score': f"{item['confidence']:.1%}"} for item in peaks],
        })
    video = record.kind == DetectionRecord.Kind.VIDEO
    hits = []
    if video:
        for hit in record.boxes:
            seconds = hit['time']
            hits.append({
                'time': seconds, 'label': f'{int(seconds // 60):02d}:{seconds % 60:05.2f}',
                'rows': _rows(hit['boxes']),
            })
    available = bool(
        record.result_name and not record.result_expired
        and FileSystemStorage(location=settings.DETECTION_ROOT).exists(record.result_name)
    )
    return render(request, 'detection/detail.html', {
        'record': record, 'video': video, 'hits': hits, 'available': available,
        'rows': [] if video else _rows(record.boxes), 'threshold': round(record.threshold * 100),
    })


@never_cache
@login_required
@require_safe
def status(request, pk):
    record = get_object_or_404(_readable(request.user).only('owner_id', 'kind', 'status', 'progress'), pk=pk)
    if record.is_camera and record.pending:
        camera.expire(record.owner_id)
        record.refresh_from_db(fields=['status'])
    return JsonResponse({'status': record.status, 'label': record.status_label,
                         'progress': None if record.is_camera else record.progress, 'pending': record.pending})


@never_cache
@login_required
@require_POST
def retry(request, pk):
    try:
        jobs.retry(request.user, pk)
    except DetectionRecord.DoesNotExist:
        raise Http404 from None
    except ValidationError as exc:
        messages.error(request, exc.messages[0])
    return redirect('detection_detail', pk=pk)


def _read_range(path, start, size):
    with path.open('rb') as file:
        file.seek(start)
        while size:
            chunk = file.read(min(size, 64 * 1024))
            if not chunk:
                break
            size -= len(chunk)
            yield chunk


def _partial_video(path, header):
    """支持浏览器拖动进度条时的单段 HTTP Range 请求。"""
    total = path.stat().st_size
    match = re.fullmatch(r'bytes=(\d{0,18})-(\d{0,18})', header.strip())
    if match and any(match.groups()):
        first, last = match.groups()
        start = int(first) if first else max(0, total - int(last))
        end = min(total - 1, int(last)) if first and last else total - 1
        if start <= end:
            size = end - start + 1
            response = StreamingHttpResponse(_read_range(path, start, size), status=206, content_type='video/mp4')
            response['Content-Length'] = size
            response['Content-Range'] = f'bytes {start}-{end}/{total}'
            return response
    return HttpResponse(status=416, headers={'Content-Range': f'bytes */{total}'})


@never_cache
@login_required
@require_safe
def result_file(request, pk, kind='image'):
    record = get_object_or_404(
        _readable(request.user).defer('boxes'), pk=pk, kind=kind, status=DetectionRecord.Status.DONE,
    )
    if not record.result_name or record.result_expired:
        raise Http404
    path = Path(FileSystemStorage(location=settings.DETECTION_ROOT).path(record.result_name))
    video = kind == DetectionRecord.Kind.VIDEO
    try:
        if video and 'Range' in request.headers:
            response = _partial_video(path, request.headers['Range'])
        else:
            response = FileResponse(path.open('rb'), content_type='video/mp4' if video else 'image/jpeg')
    except FileNotFoundError:
        raise Http404 from None
    if video:
        response['Accept-Ranges'] = 'bytes'
    filename = f'{settings.SITE_NAME}-{record.pk.hex[:12]}{path.suffix}'
    response['Content-Disposition'] = content_disposition_header(request.GET.get('download') == '1', filename)
    return response
