from datetime import timedelta
from hashlib import sha256
from io import BytesIO, StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import av
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import OperationalError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from accounts.models import User
from . import jobs, videos
from .management.commands.detection_worker import Command
from .models import DetectionRecord as Record

VERSION = sha256(b'').hexdigest()


def clip(size=(240, 160), frames=24, fps=12):
    """生成小型 MP4，测试不依赖本地样片和模型推理。"""
    buf = BytesIO()
    with av.open(buf, 'w', format='mp4') as output:
        track = output.add_stream('libx264', rate=fps)
        track.codec_context.width, track.codec_context.height = size
        track.codec_context.pix_fmt = 'yuv420p'
        for i in range(frames):
            frame = av.VideoFrame.from_image(Image.new('RGB', size, (i, 100, 55)))
            for packet in track.encode(frame):
                output.mux(packet)
        for packet in track.encode():
            output.mux(packet)
    return SimpleUploadedFile('巡检.MP4', buf.getvalue(), content_type='video/mp4')


class VideoTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        weights = self.root / 'best.pt'
        weights.touch()
        self.enterContext(override_settings(DETECTION_ROOT=self.root, FIRE_WEIGHTS=weights))
        self.owner = User.objects.create_user('ranger')
        self.other = User.objects.create_user('visitor')
        self.client.force_login(self.owner)

    @patch('detection.images.predict')
    def test_queue_timeline_and_seeking(self, predict):
        box = {'class_id': 1, 'confidence': .83, 'xyxy': [20, 40, 130, 120]}
        predict.side_effect = [(VERSION, [box] if i == 3 else []) for i in range(6)]
        result = self.client.post(reverse('dashboard'), {'media': clip()})
        row = Record.objects.get()
        status = reverse('detection_status', args=[row.pk])
        video = reverse('detection_video', args=[row.pk])
        self.assertEqual(self.client.get(status).json()['status'], 'queued')
        self.assertContains(self.client.get(result.url), '可以离开本页')
        self.assertTrue(jobs.source_path(row).exists())
        self.assertEqual(self.client.get(video).status_code, 404)
        predict.assert_not_called()

        call_command('detection_worker', once=True, stdout=StringIO())
        row.refresh_from_db()
        self.assertEqual(predict.call_count, 6)
        self.assertEqual(self.client.get(status).json()['progress'], 100)
        self.assertEqual(row.boxes, [{'time': 1, 'boxes': [box]}])
        self.assertFalse(jobs.source_path(row).exists())
        page = self.client.get(result.url)
        for text in ('抽检 6 帧', '00:01.00', '火焰 83.0%'):
            self.assertContains(page, text)
        with av.open(str(self.root / row.result_name)) as output:
            self.assertEqual(len(output.streams.audio), 0)
            stream = output.streams.video[0]
            self.assertEqual(stream.codec_context.name, 'h264')
            self.assertEqual(stream.average_rate, 3)
            self.assertEqual(len(list(output.decode(stream))), 6)

        download = self.client.get(video + '?download=1')
        self.assertIn('attachment', download['Content-Disposition'])
        self.assertIn('no-store', download['Cache-Control'])
        data = b''.join(download.streaming_content)
        for header, expected in [('4-11', data[4:12]), ('-20', data[-20:]), ('16-', data[16:])]:
            part = self.client.get(video, HTTP_RANGE='bytes=' + header)
            self.assertEqual(part.status_code, 206)
            self.assertEqual(part['Content-Type'], 'video/mp4')
            self.assertEqual(b''.join(part.streaming_content), expected)
        self.assertEqual(self.client.get(video, HTTP_RANGE='bytes=99999999-').status_code, 416)
        self.assertEqual(self.client.get(reverse('detection_image', args=[row.pk])).status_code, 404)
        self.client.force_login(self.other)
        for url in (status, result.url, video, video + '?download=1'):
            self.assertEqual(self.client.get(url, HTTP_RANGE='bytes=0-').status_code, 404)

    def test_invalid_and_oversized_uploads(self):
        files = [
            (SimpleUploadedFile('bad.mp4', b'fake'), '真实的 MP4'),
            (SimpleUploadedFile('broken.mp4', b'0000ftypisom'), '无法解码'),
            (clip(frames=61, fps=1), '60 秒'),
            (clip(size=(1922, 64), frames=1), '分辨率'),
        ]
        for file, message in files:
            response = self.client.post(reverse('dashboard'), {'media': file})
            self.assertContains(response, message, status_code=400)
        oversized = clip()
        oversized.size = videos.MAX_BYTES + 1
        with self.assertRaisesMessage(ValidationError, '50 MB'):
            jobs.submit(self.owner, oversized)
        with patch('detection.jobs.shutil.disk_usage') as disk:
            disk.return_value.free = jobs.RESERVE
            with self.assertRaisesMessage(ValidationError, '磁盘'):
                jobs.submit(self.owner, clip())
        self.assertFalse(Record.objects.exists())
        self.assertFalse(list(self.root.rglob('*.input')))

    def test_queue_limit_per_user(self):
        first = jobs.submit(self.owner, clip())
        jobs._claim()
        for _ in range(2):
            jobs.submit(self.owner, clip())
        with self.assertRaisesMessage(ValidationError, '3 个任务'):
            jobs.submit(self.owner, clip())
        jobs.submit(self.other, clip())
        first.refresh_from_db()
        self.assertEqual(first.status, 'running')
        self.assertEqual(len(list(self.root.rglob('*.input'))), 4)

    def test_database_error_blocks_upload_until_worker_recovers(self):
        from threading import Event

        jobs.pending_dir()
        stop = Event()
        with patch('detection.jobs.cleanup', side_effect=OperationalError('denied')), \
                patch.object(stop, 'wait', side_effect=lambda _: stop.set()), \
                self.assertLogs('detection.management.commands.detection_worker', level='ERROR'):
            Command(stdout=StringIO()).work(stop, once=False)
        result = self.client.post(reverse('dashboard'), {'media': clip()})
        self.assertContains(result, '检测表权限', status_code=503)
        self.assertFalse(Record.objects.exists())
        call_command('detection_worker', once=True, stdout=StringIO())
        self.assertEqual(self.client.get(reverse('dashboard')).status_code, 200)

    def test_stale_attempt_cannot_overwrite_retry(self):
        row = jobs.submit(self.owner, clip())

        def interrupt(source, output, *args):
            output.touch()
            Record.objects.update(updated_at=timezone.now() - timedelta(minutes=4))
            jobs.mark_interrupted()
            jobs.retry(self.owner, row.pk)
            return VERSION, [], '过期结果'

        with patch('detection.videos.process', side_effect=interrupt):
            jobs.run_next()
        row.refresh_from_db()
        self.assertEqual(row.status, 'queued')
        self.assertTrue(jobs.source_path(row).is_file())
        self.assertFalse(list(self.root.glob('*.mp4')))

    @patch('detection.images.predict', return_value=(VERSION, []))
    def test_retry_and_retention(self, predict):
        row = jobs.submit(self.owner, clip())
        jobs._claim()
        Record.objects.update(updated_at=timezone.now() - timedelta(minutes=4))
        partial = self.root / f'{row.pk.hex}-1.mp4'
        partial.touch()
        jobs.cleanup()
        row.refresh_from_db()
        self.assertEqual(row.status, 'paused')
        self.assertFalse(partial.exists())
        self.assertTrue(jobs.source_path(row).exists())
        retry = reverse('detection_retry', args=[row.pk])
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(retry).status_code, 404)
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(retry).status_code, 405)
        self.assertEqual(self.client.post(retry).status_code, 302)
        jobs.run_next()
        row.refresh_from_db()
        self.assertEqual((row.attempt, row.status), (2, 'done'))
        self.assertIn('未检测到', row.summary)
        result = self.root / row.result_name
        self.assertTrue(result.is_file())
        Record.objects.update(finished_at=timezone.now() - timedelta(days=8))
        self.assertEqual(self.client.get(reverse('detection_video', args=[row.pk])).status_code, 404)
        jobs.cleanup()
        self.assertFalse(result.exists())
        self.assertContains(self.client.get(reverse('detection_detail', args=[row.pk])), '已过期')
        Record.objects.update(finished_at=timezone.now() - timedelta(days=31))
        jobs.cleanup()
        self.assertFalse(Record.objects.exists())

    def test_retry_window_expires(self):
        row = jobs.submit(self.owner, clip())
        Record.objects.update(status='paused', updated_at=timezone.now() - timedelta(hours=2))
        with self.assertRaisesMessage(ValidationError, '期限已过'):
            jobs.retry(self.owner, row.pk)
        jobs.cleanup()
        row.refresh_from_db()
        self.assertEqual(row.status, 'failed')
        self.assertFalse(jobs.source_path(row).exists())

    def test_failure_discards_incomplete_output(self):
        row = jobs.submit(self.owner, clip())
        with patch('detection.images.predict', side_effect=[
            (VERSION, []), ValidationError('视频处理异常'),
        ]):
            jobs.run_next()
        row.refresh_from_db()
        self.assertEqual(row.status, 'failed')
        self.assertEqual(row.summary, '视频处理异常')
        self.assertFalse(row.result_name)
        self.assertFalse(jobs.source_path(row).exists())
        self.assertFalse(list(self.root.glob('*.mp4')))
