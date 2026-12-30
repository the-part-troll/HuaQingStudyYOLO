from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from PIL import Image

from accounts.models import User
from . import jobs
from .models import DetectionRecord

VERSION = sha256(b'').hexdigest()


def upload(name='测试.png', fmt='PNG', size=(240, 160)):
    output = BytesIO()
    Image.new('RGB', size, 'white').save(output, fmt)
    return SimpleUploadedFile(name, output.getvalue(), content_type='image/png')


class DetectionTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        weights = self.root / 'best.pt'
        weights.touch()
        conf = override_settings(DETECTION_ROOT=self.root, FIRE_WEIGHTS=weights)
        conf.enable()
        self.addCleanup(conf.disable)
        self.owner = User.objects.create_user('ranger')
        self.other = User.objects.create_user('visitor')
        self.client.force_login(self.owner)
        self.dashboard = reverse('dashboard')
        self.records = reverse('detection_records')

    def test_requires_login_and_csrf(self):
        client = Client()
        for url in (self.dashboard, self.records, '/streamTest'):
            self.assertEqual(client.get(url).status_code, 302)
        self.assertEqual(client.post(self.dashboard, {'image': upload()}).status_code, 302)
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.owner)
        self.assertEqual(client.post(self.dashboard, {'image': upload()}).status_code, 403)
        self.assertContains(self.client.get('/'), 'href="/dashboard/"')
        self.assertEqual(self.client.get('/streamTest').status_code, 200)
        self.assertFalse(DetectionRecord.objects.exists())

    @patch('detection.images.predict', return_value=(VERSION, [
        {'class_id': 1, 'confidence': .864, 'xyxy': [20, 30, 150, 120]},
        {'class_id': 0, 'confidence': .745, 'xyxy': [80, 70, 210, 150]},
    ]))
    def test_upload_results_and_owner_isolation(self, predict):
        response = self.client.post(self.dashboard, {
            'image': upload('../独有图片.JPG', 'JPEG'), 'owner': self.other.pk,
            'threshold': 0, 'weight_name': 'last.pt',
        })
        predict.assert_not_called()
        self.assertTrue(jobs.run_next())
        row = DetectionRecord.objects.get()
        detail = reverse('detection_detail', args=[row.pk])
        image = reverse('detection_image', args=[row.pk])
        self.assertRedirects(response, detail)
        self.assertEqual(row.owner, self.owner)
        self.assertEqual(row.filename, '独有图片.JPG')
        self.assertEqual(row.status, 'done')
        self.assertEqual(row.threshold, .30)
        self.assertEqual(row.weight_name, 'best.pt')
        self.assertEqual(row.weight_sha256, VERSION)
        self.assertGreaterEqual(row.finished_at, row.started_at)
        self.assertEqual(row.boxes[1]['xyxy'], [80, 70, 210, 150])
        self.assertNotIn('独有图片', row.result_name)
        self.assertEqual(list(self.root.glob('*.jpg')), [self.root / row.result_name])
        self.assertFalse(jobs.source_path(row).exists())
        with Image.open(self.root / row.result_name) as output:
            self.assertEqual(output.format, 'JPEG')
            self.assertEqual(output.size, (240, 160))
            self.assertNotEqual(output.getpixel((20, 30)), (255, 255, 255))
        page = self.client.get(detail)
        for value in ('86.4%', '74.5%', '烟雾 1 处，火焰 1 处'):
            self.assertContains(page, value)
        self.assertContains(self.client.get(self.records), row.filename)
        for url in (image, image + '?download=1'):
            result = self.client.get(url)
            self.assertEqual(result['Content-Type'], 'image/jpeg')
            self.assertIn('no-store', result['Cache-Control'])
            self.assertIn('attachment' if '?' in url else 'inline', result['Content-Disposition'])
            self.assertEqual(b''.join(result.streaming_content), (self.root / row.result_name).read_bytes())
            self.assertTrue(result.closed)
        self.client.force_login(self.other)
        self.assertNotContains(self.client.get(self.records), row.filename)
        for url in (detail, image, image + '?download=1', '/private/results/' + row.result_name):
            self.assertEqual(self.client.get(url).status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get(image).status_code, 302)
        self.assertEqual(self.client.get(detail).status_code, 302)
        predict.assert_called_once()

    @patch('detection.images.predict')
    def test_reject_bad_uploads_before_inference(self, predict):
        cases = [
            {}, {'image': [upload(), upload()]}, {'image': upload('bad.jpg')},
            {'image': upload('wrong.gif')}, {'image': SimpleUploadedFile('bad.png', b'not an image')},
            {'image': SimpleUploadedFile('too-big.jpg', b'x' * (10 * 1024 * 1024 + 1))},
        ]
        for data in cases:
            self.assertEqual(self.client.post(self.dashboard, data).status_code, 400)
        with patch('detection.images.MAX_PIXELS', 100):
            self.assertContains(self.client.post(self.dashboard, {'image': upload()}), '万像素', status_code=400)
        predict.assert_not_called()
        self.assertFalse(DetectionRecord.objects.exists())
        self.assertFalse(list(self.root.glob('**/*.input')))

    @patch('detection.images.predict', return_value=(VERSION, []))
    def test_no_detections_and_unavailable_file(self, predict):
        response = self.client.post(self.dashboard, {'image': upload()})
        jobs.run_next()
        row = DetectionRecord.objects.get()
        self.assertEqual(row.status, 'done')
        self.assertContains(self.client.get(response.url), '本次未检测到烟雾或火焰')
        (self.root / row.result_name).unlink()
        self.assertContains(self.client.get(response.url), '标框图已不可用')
        self.assertEqual(self.client.get(reverse('detection_image', args=[row.pk])).status_code, 404)

    @patch('detection.images.predict', side_effect=RuntimeError('model unavailable'))
    def test_inference_failure(self, predict):
        response = self.client.post(self.dashboard, {'image': upload()})
        with self.assertLogs('detection.jobs', level='ERROR'):
            jobs.run_next()
        row = DetectionRecord.objects.get()
        self.assertEqual(row.status, 'failed')
        self.assertFalse(row.result_name)
        page = self.client.get(response.url)
        self.assertContains(page, '处理失败')
        self.assertNotContains(page, '未检测到')
        self.assertNotContains(page, 'model unavailable')

    def test_filter_and_pagination(self):
        for i in range(9):
            self.owner.detections.create(filename=f'{i}.jpg', weight_name='best.pt', threshold=.3, status='done')
        self.owner.detections.create(filename='failed.png', weight_name='best.pt', threshold=.3, status='failed')
        self.other.detections.create(filename='private.png', weight_name='best.pt', threshold=.3)
        first = self.client.get(self.records, {'kind': 'image', 'status': 'done'})
        self.assertEqual(len(first.context['page']), 8)
        self.assertNotContains(first, 'failed.png')
        self.assertNotContains(first, 'private.png')
        self.assertContains(first, 'page=2')
        self.assertEqual(len(self.client.get(self.records, {'status': 'done', 'page': 2}).context['page']), 1)
        self.assertContains(self.client.get(self.records, {'kind': 'video'}), '没有符合条件的记录')
