from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.admin.models import LogEntry
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from accounts.models import User
from . import images, jobs
from .models import DetectionRecord as Record, FireModel
from .test_images import upload
from .test_videos import clip


class ManagementTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.best, self.last = self.root / 'best.pt', self.root / 'last.pt'
        self.best.write_bytes(b'best')
        self.last.write_bytes(b'last')
        self.enterContext(override_settings(
            DETECTION_ROOT=self.root / 'results', FIRE_WEIGHTS=self.best, CAMERA_WEIGHTS=self.root / 'yolo26m.pt',
        ))
        (self.root / 'yolo26m.pt').touch()
        self.manager = User.objects.create_superuser('manager')
        self.owner = User.objects.create_user('owner')
        self.other = User.objects.create_user('visitor')
        self.client.force_login(self.manager)
        self.account = reverse('admin:accounts_user_change', args=[self.owner.pk])
        self.config = reverse('admin:detection_firemodel_changelist')
        self.records = reverse('admin:detection_detectionrecord_changelist')
        self.ban = {'action': 'ban', 'version': 0, 'reason': '违规上传'}
        self.restore = {'action': 'restore', 'version': 1, 'reason': '复核通过'}

    def switch(self, code, threshold=None):
        config = FireModel.objects.get()
        return self.client.post(self.config, {
            'code': code, 'previous': config.version,
            'threshold_percent': config.threshold_percent if threshold is None else threshold,
        })

    def test_admin_login_shares_failure_limit_with_home(self):
        user = Client(REMOTE_ADDR='192.0.2.8')
        self.addCleanup(cache.delete, 'login-failures:192.0.2.8')
        login = reverse('admin:login')
        self.manager.set_password('test-only-password')
        self.manager.save(update_fields=['password'])
        for url in (login, '/', login, '/', login):
            user.post(url, {'username': 'manager', 'password': 'wrong'})
        valid = {'username': 'manager', 'password': 'test-only-password'}
        self.assertContains(user.post(login, valid), '登录失败次数过多')
        self.assertEqual(user.post('/', valid).status_code, 429)
        self.assertEqual(user.get(self.records).status_code, 302)
        self.assertEqual(Client(REMOTE_ADDR='192.0.2.9').post(login, valid).status_code, 302)

    def test_only_active_superuser_and_csrf(self):
        self.assertContains(self.client.get('/dashboard/'), '管理后台')
        overview = self.client.get(reverse('admin:index'))
        self.assertContains(overview, 'best.pt')
        self.assertEqual(overview.context['accounts'], {'total': 2, 'banned': 0})
        for user in (None, self.owner, User.objects.create_user('staff', is_staff=True),
                     User.objects.create_superuser('inactive', is_active=False)):
            visitor = Client()
            if user:
                visitor.force_login(user)
            for url in ('/admin/', self.records, self.account, self.config):
                self.assertEqual(visitor.get(url).status_code, 302)
            self.assertEqual(visitor.post(self.account, self.ban).status_code, 302)
            self.assertEqual(visitor.post(self.config, {
                'code': 'best', 'threshold_percent': 23, 'previous': FireModel.objects.get().version,
            }).status_code, 302)
        protected = Client(enforce_csrf_checks=True)
        protected.force_login(self.manager)
        for url in (self.account, self.config):
            self.assertEqual(protected.post(url, self.ban).status_code, 403)
        self.assertEqual(self.client.get(self.account).status_code, 200)
        self.assertEqual(self.client.get(reverse('admin:accounts_user_add')).status_code, 403)
        self.assertEqual(self.client.post(reverse('admin:accounts_user_delete', args=[self.owner.pk])).status_code, 403)
        self.assertEqual(FireModel.objects.get().code, 'best')
        self.assertEqual(FireModel.objects.get().threshold_percent, 30)
        self.assertTrue(User.objects.get(pk=self.owner.pk).is_active)
        self.assertFalse(LogEntry.objects.exists())

    def test_cannot_ban_admin_or_skip_reason_and_stale_forms(self):
        for admin in (self.manager, User.objects.create_superuser('protected')):
            response = self.client.post(reverse('admin:accounts_user_change', args=[admin.pk]), self.ban)
            self.assertEqual(response.status_code, 403)
        self.client.post(self.account, {**self.ban, 'reason': '   '})
        self.client.post(self.account, {**self.ban, 'version': 2})
        self.client.post(self.account, {'is_active': False, 'is_superuser': True})
        self.owner.refresh_from_db()
        self.assertTrue(self.owner.is_active)
        self.assertFalse(self.owner.is_superuser)
        self.assertEqual(self.owner.session_version, 0)
        self.assertFalse(LogEntry.objects.exists())

    def test_disable_revokes_even_idle_sessions_after_restore(self):
        active, idle = Client(), Client()
        active.force_login(self.owner)
        idle.force_login(self.owner)
        self.assertEqual(active.get('/dashboard/').status_code, 200)
        self.assertEqual(self.client.post(self.account, self.ban).status_code, 302)
        self.assertEqual(active.get('/dashboard/').status_code, 302)
        self.assertFalse(User.objects.get(pk=self.owner.pk).is_active)
        self.assertEqual(self.client.post(self.account, self.restore).status_code, 302)
        self.assertEqual(idle.get('/dashboard/records/').status_code, 302)
        self.assertEqual(active.get('/dashboard/').status_code, 302)
        self.client.post(self.account, self.ban)
        self.owner.refresh_from_db()
        self.assertTrue(self.owner.is_active)
        self.assertEqual(self.owner.session_version, 2)
        active.force_login(self.owner)
        self.assertEqual(active.get('/dashboard/').status_code, 200)
        logs = LogEntry.objects.order_by('id')
        self.assertEqual(logs.count(), 2)
        self.assertEqual(logs[0].user, self.manager)
        self.assertIn('违规上传', logs[0].change_message)
        self.assertIn('复核通过', logs[1].change_message)
        self.assertContains(self.client.get(reverse('admin:admin_logentry_changelist')), '违规上传')

    def test_ban_during_prediction_prevents_publication_and_closes_camera(self):
        visitor = Client()
        visitor.force_login(self.owner)
        session = visitor.post(reverse('camera_start')).json()
        first = jobs.submit(self.owner, upload())
        queued = jobs.submit(self.owner, upload())

        def ban_while_running(*args):
            self.client.post(self.account, self.ban)
            with self.assertRaises(ValidationError):
                jobs.submit(self.owner, upload())
            self.client.post(self.account, self.restore)
            return images.fingerprint(self.best), []

        with patch('detection.images.predict', side_effect=ban_while_running):
            jobs.run_next()
        self.assertEqual(self.owner.detections.filter(status='failed', result_name='').count(), 3)
        self.assertEqual(visitor.post(session['stop']).status_code, 302)
        self.assertFalse(jobs.run_next())
        jobs.cleanup()
        for row in (first, queued):
            self.assertFalse(jobs.source_path(row).exists())
        self.assertFalse(list(self.root.rglob('*.jpg')))

    def test_record_filters_and_private_results(self):
        start = datetime(2026, 12, 28, 16, 10, tzinfo=timezone.utc)

        def add(owner, kind, name, **fields):
            return owner.detections.create(
                kind=kind, weight_name='best.pt', threshold=.3, filename=name, status='done', **fields,
            )
        record = add(self.owner, 'image', 'unique.jpg', started_at=start, result_name='image.jpg')
        add(self.other, 'image', 'other.jpg', started_at=start)
        add(self.owner, 'image', 'earlier.jpg', started_at=start - timedelta(hours=1))
        video = add(self.owner, 'video', 'clip.mp4', started_at=start, result_name='clip.mp4')
        cam = add(self.owner, 'camera', '识别', boxes=[{'label': '公交车', 'confidence': .93}])
        root = jobs.pending_dir().parent
        (root / 'image.jpg').write_bytes(b'image')
        (root / 'clip.mp4').write_bytes(b'video')
        filtered = self.client.get(self.records, {
            'owner__id__exact': self.owner.pk, 'kind__exact': 'image', 'status__exact': 'done', 'day': '2026-12-29',
        })
        self.assertContains(filtered, 'unique.jpg')
        self.assertEqual(list(filtered.context['cl'].result_list), [record])
        self.assertNotContains(self.client.get(reverse('detection_records')), 'unique.jpg')
        detail = reverse('detection_detail', args=[record.pk])
        self.assertRedirects(self.client.get(reverse('admin:detection_detectionrecord_change', args=[record.pk])), detail)
        self.assertContains(self.client.get(reverse('detection_detail', args=[cam.pk])), '公交车')
        result = self.client.get(reverse('detection_image', args=[record.pk]))
        self.assertEqual(b''.join(result.streaming_content), b'image')
        video_url = reverse('detection_video', args=[video.pk])
        part = self.client.get(video_url, HTTP_RANGE='bytes=1-3')
        self.assertEqual(b''.join(part.streaming_content), b'ide')
        self.assertEqual(self.client.post(reverse('detection_retry', args=[record.pk])).status_code, 404)
        self.client.force_login(self.other)
        for url in (detail, video_url, reverse('detection_status', args=[record.pk])):
            self.assertEqual(self.client.get(url).status_code, 404)

    def test_threshold_bounds_and_stale_form(self):
        previous = FireModel.objects.get().version
        with patch('detection.images.load_fire_model') as load:
            for invalid in (22, 36, '23.5', '0.30', '', 'bad'):
                self.assertIn('threshold_percent', self.switch('last', invalid).context['form'].errors)
            self.assertFalse(LogEntry.objects.exists())
            self.assertEqual(self.switch('best', 23).status_code, 302)
            stale = self.client.post(self.config, {'code': 'best', 'threshold_percent': 35, 'previous': previous})
            self.assertContains(stale, '模型配置已更新')
            load.assert_not_called()
        self.assertEqual(FireModel.objects.get().threshold_percent, 23)
        for invalid in (22, 36):
            with self.assertRaises(IntegrityError), transaction.atomic():
                FireModel.objects.update(threshold_percent=invalid)
        self.assertEqual(LogEntry.objects.count(), 1)
        self.assertIn('阈值 30%', LogEntry.objects.get().change_message)
        self.assertContains(self.client.get(reverse('admin:index')), '置信度阈值 23%')

    def test_image_video_and_camera_thresholds(self):
        self.assertEqual(self.switch('best', 23).status_code, 302)
        visitor = Client()
        visitor.force_login(self.owner)
        self.assertContains(visitor.get('/dashboard/'), '23%')
        visitor.post('/dashboard/', {'media': upload(), 'threshold_percent': 34, 'threshold': .34})
        photo = self.owner.detections.get()
        self.assertEqual(self.switch('best', 35).status_code, 302)
        self.assertContains(visitor.get('/dashboard/'), '35%')
        video = jobs.submit(self.owner, clip(frames=12))
        visitor.post(reverse('camera_start'))
        self.assertEqual(self.owner.detections.get(kind='camera').threshold, .30)
        self.assertEqual(self.switch('best', 28).status_code, 302)
        with patch('detection.images.predict', return_value=(images.fingerprint(self.best), [])) as predict:
            self.assertTrue(jobs.run_next())
            self.assertTrue(jobs.run_next())
        self.assertEqual([call.args[2] for call in predict.call_args_list], [.23, .35, .35, .35])
        for row, percent in ((photo, 23), (video, 35)):
            row.refresh_from_db()
            self.assertEqual((row.status, row.threshold), ('done', percent / 100))
            self.assertContains(visitor.get(reverse('detection_detail', args=[row.pk])), f'阈值 {percent}%')

    def test_model_switch_pins_jobs_and_audits(self):
        def validate(path):
            return None, images.fingerprint(path)

        a = jobs.submit(self.owner, upload())
        self.assertEqual(a.weight_sha256, images.fingerprint(self.best))
        with patch('detection.images.load_fire_model', side_effect=validate):
            self.assertEqual(self.switch('last', 32).status_code, 302)
            self.assertContains(self.client.get('/dashboard/'), 'last.pt')
            b = jobs.submit(self.other, upload())
            self.assertEqual(b.threshold, .32)
            self.client.post(self.config, {'code': 'best', 'threshold_percent': 23, 'previous': 'best--30'})
            self.assertEqual(FireModel.objects.get().code, 'last')
            self.assertEqual(self.switch('best').status_code, 302)
        with patch('detection.images.predict', side_effect=lambda image, path, conf: (images.fingerprint(path), [])):
            jobs.run_next()
            jobs.run_next()
        for row, path in ((a, self.best), (b, self.last)):
            row.refresh_from_db()
            self.assertEqual((row.status, row.weight_name, row.weight_sha256), ('done', path.name, images.fingerprint(path)))
        self.assertEqual(FireModel.objects.get().code, 'best')
        self.assertEqual(FireModel.objects.get().threshold_percent, 32)
        self.assertEqual(LogEntry.objects.count(), 2)
        self.client.post(reverse('camera_start'))
        self.assertEqual(self.manager.detections.get().weight_name, 'yolo26m.pt')

    def test_switch_during_inference_and_retry_keep_original_model(self):
        def switch_during_prediction(image, path, conf):
            self.assertEqual(self.switch('last', 25).status_code, 302)
            return images.fingerprint(path), []

        first = jobs.submit(self.owner, upload())
        with patch('detection.images.load_fire_model', side_effect=lambda path: (None, images.fingerprint(path))):
            with patch('detection.images.predict', side_effect=switch_during_prediction):
                jobs.run_next()
            first.refresh_from_db()
            self.assertEqual((first.status, first.weight_name, first.threshold), ('done', 'best.pt', .30))
            second = jobs.submit(self.other, upload())
            self.assertEqual(jobs._claim().pk, second.pk)
            Record.objects.filter(pk=second.pk).update(updated_at=second.updated_at - jobs.TIMEOUT)
            jobs.mark_interrupted()
            self.assertEqual(self.switch('best', 34).status_code, 302)
        jobs.retry(self.other, second.pk)
        with patch('detection.images.predict', side_effect=lambda image, path, conf: (images.fingerprint(path), [])):
            jobs.run_next()
        second.refresh_from_db()
        self.assertEqual((second.status, second.weight_name, second.attempt), ('done', 'last.pt', 2))
        self.assertEqual(second.threshold, .25)

    def test_bad_model_preserves_active_selection(self):
        with patch('detection.images.load_model') as load:
            self.switch('../last')
            load.assert_not_called()
            for task, names in [('segment', {0: 'smoke', 1: 'fire'}), ('detect', {0: 'person'})]:
                load.return_value = SimpleNamespace(task=task, names=names), images.fingerprint(self.last)
                self.assertContains(self.switch('last'), '目标检测模型')
            load.side_effect = ValueError('bad checkpoint')
            with self.assertLogs('detection.admin', level='WARNING'):
                self.assertContains(self.switch('last', 24), '模型加载失败')
        self.assertEqual(FireModel.objects.get().threshold_percent, 30)
        self.last.unlink()
        self.assertContains(self.switch('last'), '找不到 last.pt')
        self.assertEqual(FireModel.objects.get().code, 'best')
        self.assertFalse(LogEntry.objects.exists())
        row = jobs.submit(self.owner, upload())
        self.best.write_bytes(b'new version')
        with patch('detection.images.predict') as predict:
            jobs.run_next()
            predict.assert_not_called()
        row.refresh_from_db()
        self.assertEqual(row.status, 'failed')
        self.assertIn('权重文件已变化', row.summary)

    def test_audit_failure_rolls_back_change(self):
        with patch('detection.admin.FireModelAdmin.log_change', side_effect=RuntimeError('audit unavailable')):
            with self.assertRaises(RuntimeError):
                self.switch('best', 24)
        self.assertEqual(FireModel.objects.get().threshold_percent, 30)
        with patch('accounts.admin.AccountAdmin.log_change', side_effect=RuntimeError('audit unavailable')):
            with self.assertRaises(RuntimeError):
                self.client.post(self.account, self.ban)
        self.owner.refresh_from_db()
        self.assertTrue(self.owner.is_active)
        self.assertEqual(self.owner.session_version, 0)
