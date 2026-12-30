"""邮箱登录和找回密码的集成测试。所有邮件都留在内存里。"""

import re
from datetime import timedelta
from unittest.mock import patch
from urllib.parse import urlsplit

from django.contrib.auth.tokens import default_token_generator
from django.core import mail
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import User
from .password_reset import mail_pool


@override_settings(
    EMAIL_CONFIGURED=True,
    SITE_URL='https://demo.example.com',
    MAILERS={'default': {'BACKEND': 'django.core.mail.backends.locmem.EmailBackend'}},
)
class EmailLoginAndResetTests(TestCase):
    address = 'ranger@example.com'
    old = 'Mountain-Pine!3851'
    new = 'River-Stone!6429'

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        # 让发信任务在断言之前完成。
        submit = patch.object(mail_pool, 'submit', side_effect=lambda fn, *args: fn(*args))
        submit.start()
        self.addCleanup(submit.stop)
        self.user = User.objects.create_user(
            'ranger', self.address, self.old, email_verified_at=timezone.now(),
        )
        self.url = reverse('password_reset')
        self.email_login = {'action': 'email_login', 'email': self.address.upper(), 'password': self.old}
        self.username_login = {'action': 'login', 'username': self.user.username, 'password': self.old}
        self.change = {'new_password1': self.new, 'new_password2': self.new}

    def request_link(self, **headers):
        response = self.client.post(self.url, {'email': self.address.upper()}, **headers)
        self.assertRedirects(response, reverse('password_reset_done'))
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertEqual(message.to, [self.address])
        link = re.search(r'https?://\S+', message.body).group()
        self.assertTrue(link.startswith('https://demo.example.com/reset/'))
        return urlsplit(link).path

    def test_explicit_login_methods_and_remember(self):
        other = User.objects.create_user(self.address, password=self.old)
        response = self.client.post('/', {**self.email_login, 'remember': 'on'})
        self.assertRedirects(response, '/streamTest', fetch_redirect_response=False)
        self.assertFalse(self.client.session.get_expire_at_browser_close())
        self.assertEqual(self.client.session['_auth_user_id'], str(self.user.pk))
        self.client.logout()
        self.client.post('/', {**self.username_login, 'username': self.address})
        self.assertEqual(self.client.session['_auth_user_id'], str(other.pk))

    def test_unverified_or_disabled_cannot_login_by_email(self):
        self.user.email_verified_at = None
        self.user.save()
        self.assertContains(self.client.post('/', self.email_login), '邮箱或密码不正确')
        self.user.email_verified_at = timezone.now()
        self.user.is_active = False
        self.user.save()
        self.assertContains(self.client.post('/', self.email_login), '邮箱或密码不正确')
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_changed_email_does_not_inherit_verification(self):
        link = self.request_link()
        self.user.email = 'changed@example.com'
        self.user.save(update_fields=['email'])
        self.user.refresh_from_db()
        self.assertIsNone(self.user.email_verified_at)
        self.assertContains(self.client.get(link), '重置链接已失效')
        self.client.post(self.url, {'email': self.user.email})
        self.assertEqual(len(mail.outbox), 1)

    def test_failures_share_the_same_login_limit(self):
        for i in range(5):
            data = self.username_login if i % 2 else self.email_login
            self.client.post('/', {**data, 'password': 'incorrect'})
        self.assertEqual(self.client.post('/', self.username_login).status_code, 429)
        self.assertEqual(self.client.post('/', self.email_login).status_code, 429)
        self.assertEqual(self.client.post(self.url, {'email': self.address}).status_code, 302)
        self.assertEqual(len(mail.outbox), 1)

    @override_settings(ALLOWED_HOSTS=['testserver', 'other.example.org'])
    def test_trusted_link_and_no_disclosure(self):
        self.request_link(HTTP_HOST='other.example.org')
        User.objects.create_user('unverified', 'new@example.com', self.old)
        User.objects.create_user('inactive', 'off@example.com', self.old,
                                 email_verified_at=timezone.now(), is_active=False)
        User.objects.create_user('unusable', 'none@example.com', email_verified_at=timezone.now())
        for address in ('new@example.com', 'off@example.com', 'none@example.com', 'unknown@example.com', self.address):
            response = self.client.post(self.url, {'email': address}, follow=True)
            self.assertEqual(response.redirect_chain, [(reverse('password_reset_done'), 302)])
            self.assertContains(response, '如果该邮箱符合条件，你将收到重置邮件')
        self.assertEqual(len(mail.outbox), 1)

    def test_reset_limits_include_unknown_addresses(self):
        for i in range(10):
            self.client.post(self.url, {'email': f'test{i}@example.com'})
        self.assertRedirects(self.client.post(self.url, {'email': self.address}), reverse('password_reset_done'))
        self.assertFalse(mail.outbox)

    def test_reset_invalidates_password_sessions_and_link(self):
        old_session = Client()
        self.assertEqual(old_session.post('/', self.username_login).status_code, 302)
        link = self.request_link()
        form_url = self.client.get(link).url
        self.assertTrue(form_url.endswith('/set-password/'))
        other = Client()
        self.assertEqual(other.get(link).url, form_url)
        self.assertContains(self.client.post(form_url, {
            'new_password1': self.old, 'new_password2': self.old,
        }), '新密码不能与原密码相同')
        self.assertEqual(self.client.post(form_url, {**self.change, 'new_password2': 'mismatch'}).status_code, 200)
        self.assertRedirects(self.client.post(form_url, self.change), reverse('password_reset_complete'))
        self.assertNotIn('_auth_user_id', self.client.session)
        self.assertContains(self.client.get(link), '重置链接已失效')
        self.assertContains(other.post(form_url, self.change), '重置链接已失效')
        self.assertEqual(old_session.get('/streamTest').status_code, 302)
        self.assertContains(self.client.post('/', self.username_login), '用户名或密码不正确')
        self.assertEqual(self.client.post('/', {**self.email_login, 'password': self.new}).status_code, 302)

    def test_expiry_checked_again_when_submitting(self):
        link = self.request_link()
        form_url = self.client.get(link).url
        now = default_token_generator._now()
        with patch.object(default_token_generator, '_now', return_value=now + timedelta(minutes=29)):
            self.assertContains(self.client.get(form_url), '确认重置')
        with patch.object(default_token_generator, '_now', return_value=now + timedelta(minutes=31)):
            self.assertContains(self.client.post(form_url, self.change), '重置链接已失效')
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(self.old))

    def test_disabled_after_delivery_and_csrf(self):
        self.assertEqual(Client(enforce_csrf_checks=True).post(self.url, {'email': self.address}).status_code, 403)
        link = self.request_link()
        form_url = self.client.get(link).url
        self.user.is_active = False
        self.user.save()
        self.assertContains(self.client.post(form_url, self.change), '重置链接已失效')
        self.assertContains(self.client.get('/reset/invalid/not-valid/'), '重置链接已失效')

    def test_smtp_error_does_not_expose_account(self):
        with patch('accounts.password_reset.send_mail', side_effect=TimeoutError):
            with self.assertLogs('accounts.password_reset', level='WARNING') as logs:
                self.assertRedirects(self.client.post(self.url, {'email': self.address}), reverse('password_reset_done'))
        self.assertNotIn(self.address, str(logs.output))
        self.assertNotIn('/reset/', str(logs.output))
        self.assertFalse(mail.outbox)
