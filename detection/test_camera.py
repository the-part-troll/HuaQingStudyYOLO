from datetime import timedelta
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from accounts.models import User
from . import camera, images, jobs
from .models import DetectionRecord as Record


def jpeg(size=(320, 180)):
    buf = BytesIO()
    Image.new('RGB', size, 'blue').save(buf, 'JPEG')
    return buf.getvalue()


def box(label, score):
    return {'label': label, 'confidence': score, 'xyxy': [.1, .2, .7, .8]}


class CameraTests(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        weights = root / 'yolo26m.pt'
        weights.touch()
        self.enterContext(override_settings(CAMERA_WEIGHTS=weights, DETECTION_ROOT=root / 'private'))
        self.user = User.objects.create_user('ranger')
        self.client.force_login(self.user)
        self.page = reverse('camera')
        self.start = reverse('camera_start')

    def begin(self):
        response = self.client.post(self.start)
        self.assertEqual(response.status_code, 201)
        self.urls = response.json()
        self.record = self.user.detections.get(status='running')
        self.status = reverse('detection_status', args=[self.record.pk])

    def send(self):
        return self.client.post(self.urls['frame'], jpeg(), content_type='image/jpeg')

    def test_login_methods_and_csrf(self):
        guest = Client()
        self.assertEqual(guest.get(self.page).status_code, 302)
        self.assertEqual(guest.post(self.start).status_code, 302)
        self.assertContains(self.client.get(self.page), '开启摄像头')
        self.assertEqual(self.client.get(self.start).status_code, 405)
        protected = Client(enforce_csrf_checks=True)
        protected.force_login(self.user)
        self.assertEqual(protected.post(self.start).status_code, 403)
        self.assertFalse(Record.objects.exists())
        self.begin()
        for url in (self.urls['frame'], self.urls['stop']):
            self.assertEqual(self.client.get(url).status_code, 405)
            self.assertEqual(protected.post(url).status_code, 403)
            self.assertEqual(guest.post(url).status_code, 302)

    def test_isolation_and_no_upload_retries(self):
        self.begin()
        self.assertEqual(self.client.post(self.start).status_code, 409)
        self.assertFalse(jobs.run_next())
        self.assertEqual(self.client.post(reverse('detection_retry', args=[self.record.pk])).status_code, 404)
        self.assertContains(self.client.get(self.urls['detail']), '识别中')
        self.assertIsNone(self.client.get(self.status).json()['progress'])
        self.client.force_login(User.objects.create_user('visitor'))
        self.assertEqual(self.send().status_code, 404)
        self.assertEqual(self.client.post(self.urls['stop']).status_code, 404)
        self.assertEqual(self.client.get(self.urls['detail']).status_code, 404)
        self.assertEqual(self.client.get(self.status).status_code, 404)
        self.assertNotContains(self.client.get(reverse('detection_records')), self.record.filename)
        self.assertEqual(Record.objects.get().status, 'running')

    @patch('detection.camera.predict')
    def test_only_peaks_one_record_per_session(self, predict):
        self.begin()
        first = [box('人', .8), box('人', .7)]
        predict.return_value = ('a' * 64, first)
        result = self.send()
        self.assertIn('no-store', result['Cache-Control'])
        self.assertEqual(result.json()['boxes'], first)
        predict.return_value = ('a' * 64, [box('人', .6), box('书', .9)])
        for seconds in (20, 40, 60):
            now = self.record.started_at + timedelta(seconds=seconds)
            with patch('detection.camera.timezone.now', return_value=now):
                self.assertEqual(self.send().status_code, 200)
        with patch('detection.camera.timezone.now', return_value=self.record.started_at + timedelta(seconds=65)):
            self.client.post(self.urls['stop'])
        self.client.post(self.urls['stop'])
        self.assertEqual(self.send().status_code, 409)
        row = Record.objects.get()
        self.assertEqual(row.status, 'done')
        self.assertIn('00:01:05', row.summary)
        self.assertEqual(row.weight_name, 'yolo26m.pt')
        self.assertEqual(row.boxes, [{'label': '人', 'confidence': .8}, {'label': '书', 'confidence': .9}])
        self.assertFalse(row.result_name)
        self.assertFalse(any(p.is_file() and p.suffix != '.lock' for p in jobs.pending_dir().parent.rglob('*')))
        detail = self.client.get(self.urls['detail'])
        for text in ('最高置信度', '90.0%', '80.0%', '识别到 2 类物体'):
            self.assertContains(detail, text)
        self.assertNotContains(detail, '标框')
        self.begin()
        self.assertEqual(Record.objects.count(), 2)

    @patch('detection.camera.predict')
    def test_busy_skip_and_invalid_frames(self, predict):
        self.begin()
        for data, fmt in [(b'bad', 'image/jpeg'), (jpeg(), 'image/png'), (jpeg((641, 200)), 'image/jpeg'),
                          (b'x' * (camera.MAX_BYTES + 1), 'image/jpeg')]:
            self.assertEqual(self.client.post(self.urls['frame'], data, content_type=fmt).status_code, 400)
        with images.inference_lock():
            self.assertTrue(self.send().json()['busy'])
        self.assertEqual(self.send().status_code, 429)
        predict.assert_not_called()
        self.client.post(self.urls['stop'])
        self.assertIn('未完成有效检测', Record.objects.get().summary)

    @patch('detection.camera.predict', return_value=('a' * 64, []))
    def test_timeout_uses_last_frame_and_retains_only_summary(self, predict):
        self.begin()
        self.send()
        self.record.refresh_from_db()
        with patch('detection.camera.timezone.now', return_value=self.record.updated_at + timedelta(minutes=5)):
            jobs.cleanup()
        row = Record.objects.get()
        self.assertEqual(row.status, 'done')
        self.assertEqual(row.finished_at, self.record.updated_at)
        self.assertIn('超时结束', row.summary)
        self.assertIn('未检测到物体', row.summary)
        self.assertEqual(self.send().status_code, 409)
        Record.objects.update(finished_at=timezone.now() - timedelta(days=8))
        self.assertNotContains(self.client.get(reverse('detection_records'), {'kind': 'camera'}), '文件已过期')
        Record.objects.update(finished_at=timezone.now() - timedelta(days=31))
        jobs.cleanup()
        self.assertFalse(Record.objects.exists())

    def test_expired_session_cannot_be_revived(self):
        self.begin()
        with patch('detection.camera.timezone.now', return_value=timezone.now() + timedelta(seconds=31)):
            self.assertEqual(self.send().status_code, 409)
        self.begin()
        self.assertEqual(Record.objects.filter(status='running').count(), 1)

    def test_late_result_cannot_change_stopped_record(self):
        self.begin()

        def stop_before_result(image, threshold):
            self.client.post(self.urls['stop'])
            return 'a' * 64, [box('人', .7)]

        with patch('detection.camera.predict', side_effect=stop_before_result):
            self.assertEqual(self.send().json(), {'stopped': True})
        row = Record.objects.get()
        self.assertEqual(row.status, 'done')
        self.assertFalse(row.boxes)
        self.assertFalse(row.weight_sha256)

    def test_inference_failure_never_discloses_debug_details(self):
        self.begin()
        with patch('detection.camera.predict', side_effect=RuntimeError('private path')), \
                self.assertLogs('detection.camera', level='ERROR'):
            response = self.send()
        self.assertEqual(response.status_code, 503)
        self.assertNotIn('private path', response.json()['error'])
        self.client.post(self.urls['stop'])
        self.assertEqual(Record.objects.get().status, 'failed')
