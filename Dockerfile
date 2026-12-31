FROM python:3.13-slim-bookworm AS dependencies
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_DEFAULT_TIMEOUT=120
WORKDIR /app

RUN --mount=type=cache,target=/root/.cache/pip \
    python -m pip install --index-url https://download.pytorch.org/whl/cpu \
    torch==2.14.1 torchvision==0.29.1

COPY requirements.txt .
RUN --mount=type=cache,target=/root/.cache/pip \
    apt-get update && apt-get install -y --no-install-recommends \
        gcc pkg-config default-libmysqlclient-dev libmariadb3 libgomp1 fonts-wqy-zenhei \
    && python -m pip install -r requirements.txt && python -m pip check \
    && apt-get purge -y --auto-remove gcc pkg-config default-libmysqlclient-dev \
    && rm -rf /var/lib/apt/lists/*

FROM dependencies
ENV HOME=/home/app YOLO_CONFIG_DIR=/home/app/.config/Ultralytics \
    YOLO_OFFLINE=true YOLO_AUTOINSTALL=false OMP_NUM_THREADS=2
RUN useradd -m -u 10001 app && mkdir -p /app/private/results/.jobs \
    && chown -R app:app /app/private

COPY manage.py .
COPY YOLOSYS/ YOLOSYS/
COPY accounts/ accounts/
COPY detection/ detection/
COPY assets/ assets/
COPY templates/ templates/
COPY docker/bootstrap.py .
RUN python manage.py collectstatic --noinput --verbosity 0
COPY models/yolo26m.pt models/
COPY output/weights/best.pt output/weights/last.pt output/weights/
ENV YOLOSYS_DOCKER=1 YOLOSYS_FONT=/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc
USER app
EXPOSE 8000
CMD ["gunicorn", "YOLOSYS.wsgi:application", "--bind=0.0.0.0:8000", "--workers=1", "--threads=4", "--timeout=120"]
