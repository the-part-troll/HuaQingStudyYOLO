import logging
from pathlib import PureWindowsPath

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage
from django.core.paginator import Paginator
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_safe

from . import images
from .models import DetectionRecord

logger = logging.getLogger(__name__)


def private_files():
    return FileSystemStorage(location=settings.DETECTION_ROOT)


def run_detection(user, filename, image):
    weights = settings.FIRE_WEIGHTS
    record = DetectionRecord.objects.create(
        owner=user, filename=PureWindowsPath(filename).name[:255],
        weight_name=weights.name, threshold=settings.FIRE_CONFIDENCE,
    )
    storage = private_files()
    try:
        record.weight_sha256, record.boxes = images.predict(image, weights, record.threshold)
        record.summary = images.summarize(record.boxes)
        jpeg = images.annotated_jpeg(image, record.boxes)
        record.result_name = storage.save(f'{record.pk.hex}.jpg', ContentFile(jpeg))
        record.status = DetectionRecord.Status.DONE
    except Exception:
        logger.exception('图片处理失败，记录编号 %s', record.pk)
        record.status = DetectionRecord.Status.FAILED
        record.summary = '图片处理失败，请稍后重试。'
        record.boxes = []

    record.finished_at = timezone.now()
    try:
        record.save(update_fields=['weight_sha256', 'boxes', 'summary', 'result_name', 'status', 'finished_at'])
    except Exception:
        if record.result_name:
            storage.delete(record.result_name)
        raise
    return record


@never_cache
@login_required
@require_http_methods(['GET', 'POST'])
def dashboard(request):
    context = {
        'model_name': settings.FIRE_WEIGHTS.name,
        'threshold': round(settings.FIRE_CONFIDENCE * 100),
    }
    if request.method == 'POST':
        uploads = request.FILES.getlist('image')
        if len(uploads) != 1 or len(request.FILES) != 1:
            context['error'] = '每次请选择一张图片。'
        else:
            try:
                image = images.decode_image(uploads[0])
            except ValidationError as error:
                context['error'] = error.messages[0]
            else:
                record = run_detection(request.user, uploads[0].name, image)
                return redirect('detection_detail', pk=record.pk)
    return render(request, 'detection/dashboard.html', context, status=400 if 'error' in context else 200)


@never_cache
@login_required
@require_safe
def records(request):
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


@never_cache
@login_required
@require_safe
def detail(request, pk):
    record = get_object_or_404(request.user.detections, pk=pk)
    rows = [
        {'label': images.CLASSES[box['class_id']], 'id': box['class_id'],
         'score': f"{box['confidence']:.1%}", 'xyxy': [round(n) for n in box['xyxy']]}
        for box in record.boxes
    ]
    return render(request, 'detection/detail.html', {
        'record': record, 'rows': rows, 'threshold': round(record.threshold * 100),
        'available': bool(record.result_name and private_files().exists(record.result_name)),
    })


@never_cache
@login_required
@require_safe
def result_image(request, pk):
    record = get_object_or_404(request.user.detections, pk=pk, status=DetectionRecord.Status.DONE)
    if not record.result_name:
        raise Http404
    try:
        image = private_files().open(record.result_name, 'rb')
    except FileNotFoundError:
        raise Http404 from None
    return FileResponse(
        image, content_type='image/jpeg', as_attachment=request.GET.get('download') == '1',
        filename=f'yolosys-{record.pk.hex[:12]}.jpg',
    )
