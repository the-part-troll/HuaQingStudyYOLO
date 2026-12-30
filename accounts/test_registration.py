"""注册和旧账号登录测试。Django 测试运行器使用内存收件箱。"""

import re
from unittest.mock import patch

from django.core import mail
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from .models import User


@override_settings(
    EMAIL_CONFIGURED=True,
    MAILERS={'default': {'BACKEND': 'django.core.mail.backends.locmem.EmailBackend'}},
)
class RegistrationTests(TestCase):
    address = 'new@example.com'
    password = 'PaperBoat-7624!'

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.url = reverse('send_registration_code')

    def send(self):
        response = self.client.post(self.url, {'email': ' New@Example.com '})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(mail.outbox[-1].to, [self.address])
        code = re.search(r'\b[0-9]{6}\b', mail.outbox[-1].body).group()
        self.assertNotIn(code, response.content.decode())
        return code

    def signup(self, code, client=None, **changes):
        data = {
            'action': 'register', 'username': 'ranger', 'email': self.address,
            'code': code, 'password1': self.password, 'password2': self.password,
        }
        return (client or self.client).post(reverse('home'), {**data, **changes})

    def test_register_once_and_login(self):
        code = self.send()
        self.assertFalse(User.objects.exists())
        self.assertRedirects(self.signup(code, email=self.address.upper()), '/dashboard/',
                             fetch_redirect_response=False)
        user = User.objects.get()
        self.assertEqual(user.email, self.address)
        self.assertIsNotNone(user.email_verified_at)
        self.assertTrue(user.check_password(self.password))
        self.assertEqual(self.client.session['_auth_user_id'], str(user.pk))
        self.assertNotIn('registration', self.client.session)
        self.assertEqual(self.client.post(self.url, {'email': self.address}).status_code, 403)
        self.client.post(reverse('logout'))
        self.assertEqual(self.client.post(self.url, {'email': self.address.upper()}).status_code, 400)
        self.assertContains(self.signup(code, username='again'), '这个邮箱已注册')
        self.assertEqual(User.objects.count(), 1)
        self.assertEqual(len(mail.outbox), 1)

    def test_code_requires_same_session_email_and_valid_form(self):
        self.assertContains(self.signup('000000'), '请先在当前浏览器')
        code = self.send()
        self.assertContains(self.signup(code, Client()), '请先在当前浏览器')
        self.assertContains(self.signup(code, email='other@example.com'), '请先在当前浏览器')
        self.assertEqual(self.signup(code, password2='different').status_code, 200)
        self.assertFalse(User.objects.exists())
        self.assertEqual(self.signup(code).status_code, 302)

    def test_five_wrong_codes_invalidate_challenge(self):
        code = self.send()
        wrong = '000000' if code != '000000' else '111111'
        for i in range(4):
            self.assertContains(self.signup(wrong), f'还可尝试 {4 - i} 次')
        self.assertContains(self.signup(wrong), '验证码已失效')
        self.assertContains(self.signup(code), '请先在当前浏览器')
        self.assertFalse(User.objects.exists())

    def test_resend_supersedes_previous_code(self):
        with patch('accounts.registration.secrets.randbelow', side_effect=[1, 2]):
            with patch('accounts.registration.RESEND_DELAY', 0):
                first, second = self.send(), self.send()
        self.assertEqual(first, '000001')
        self.assertContains(self.signup(first), '验证码不正确')
        self.assertEqual(self.signup(second).status_code, 302)

    @patch('accounts.registration.CODE_TTL', 0)
    def test_expired_code(self):
        self.assertContains(self.signup(self.send()), '验证码已过期')
        self.assertFalse(User.objects.exists())

    def test_throttle_by_email_and_ip(self):
        self.send()
        blocked = Client().post(self.url, {'email': self.address})
        self.assertEqual(blocked.status_code, 429)
        self.assertGreater(blocked.json()['retry_after'], 0)
        for i in range(9):
            self.assertEqual(self.client.post(self.url, {'email': f'a{i}@example.com'}).status_code, 200)
        self.assertEqual(self.client.post(self.url, {'email': 'limit@example.com'}).status_code, 429)
        self.assertEqual(len(mail.outbox), 10)

    def test_send_checks_csrf_email_and_mail_failure(self):
        self.assertEqual(self.client.get(self.url).status_code, 405)
        self.assertEqual(Client(enforce_csrf_checks=True).post(self.url, {'email': self.address}).status_code, 403)
        self.assertEqual(self.client.post(self.url, {'email': 'invalid'}).status_code, 400)
        with patch('accounts.registration.send_mail', side_effect=TimeoutError):
            self.assertEqual(self.client.post(self.url, {'email': self.address}).status_code, 503)
        self.assertNotIn('registration', self.client.session)
        self.assertFalse(mail.outbox)
        self.send()

    @override_settings(EMAIL_CONFIGURED=False)
    def test_missing_smtp_configuration(self):
        response = self.client.post(self.url, {'email': self.address})
        self.assertEqual(response.status_code, 503)
        self.assertNotIn('registration', self.client.session)
        self.assertFalse(mail.outbox)

    def test_existing_username_login_without_email(self):
        User.objects.create_user('legacy', password=self.password)
        User.objects.create_user('another')
        self.assertEqual(User.objects.filter(email__isnull=True).count(), 2)
        response = self.client.post(reverse('home'), {
            'action': 'login', 'username': 'legacy', 'password': self.password, 'remember': 'on',
        })
        self.assertEqual(response.status_code, 302)
        self.assertFalse(self.client.session.get_expire_at_browser_close())
        self.assertFalse(mail.outbox)
