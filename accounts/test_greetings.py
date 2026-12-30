from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import requests
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import DailyGreeting, User


@override_settings(
    EMAIL_CONFIGURED=True, DEEPSEEK_API_KEY='test-only',
    MAILERS={'default': {'BACKEND': 'django.core.mail.backends.locmem.EmailBackend'}},
)
class GreetingTests(TestCase):
    def setUp(self):
        self.now = datetime(2026, 1, 1, 15, 59, tzinfo=timezone.utc)
        self.user = User.objects.create_user('tester', 'tester@example.com', email_verified_at=self.now)
        self.url = reverse('account_settings')
        # 后台任务在测试线程内直接完成，保留测试数据库连接。
        self.enterContext(patch('accounts.greetings.connections'))
        self.enterContext(patch('accounts.greetings.pool.submit', side_effect=lambda fn, *args: fn(*args)))
        self.api = self.enterContext(patch('accounts.greetings.requests.post'))
        self.api.return_value.status_code = 200

    def login(self, when):
        with patch('django.utils.timezone.now', return_value=when), self.captureOnCommitCallbacks(execute=True):
            self.user.refresh_from_db()
            self.client.force_login(self.user)

    def reply(self, content):
        self.api.return_value.json.return_value = {
            'choices': [{'finish_reason': 'stop', 'message': {'content': content}}],
        }

    def test_opt_in_then_one_decision_per_beijing_day(self):
        self.login(self.now)
        with patch('django.utils.timezone.now', return_value=self.now):
            self.assertContains(self.client.get(self.url), '已关闭')
            self.client.post(self.url, {'greeting': 'enable'})
        self.login(self.now)
        self.api.assert_not_called()
        self.reply('{"send":true,"message":"祝你一切顺利！"}')
        self.login(self.now + timedelta(minutes=2))
        self.login(self.now + timedelta(hours=5))
        self.api.assert_called_once()
        self.assertNotIn('tester', str(self.api.call_args.kwargs['json']))
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [self.user.email])
        self.assertEqual(list(DailyGreeting.objects.order_by('day').values_list('status', flat=True)), ['skipped', 'sent'])

    def test_decline_invalid_and_timeout_skip_mail(self):
        self.user.greeting_enabled = True
        self.user.save(update_fields=['greeting_enabled'])
        self.reply('{"send":false,"message":""}')
        self.login(self.now)
        self.reply('{"send":true,"message":"访问 https://example.com"}')
        self.login(self.now + timedelta(days=1))
        self.api.side_effect = requests.Timeout
        self.login(self.now + timedelta(days=2))
        self.assertEqual(list(DailyGreeting.objects.order_by('day').values_list('status', flat=True)),
                         ['declined', 'invalid', 'unavailable'])
        self.assertFalse(mail.outbox)
