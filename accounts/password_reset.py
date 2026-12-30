"""沿用 Django 的一次性链接、密码校验和会话失效机制。"""

import logging
from concurrent.futures import ThreadPoolExecutor

from django import forms
from django.conf import settings
from django.contrib.auth.forms import PasswordResetForm, SetPasswordForm
from django.contrib.auth.hashers import check_password
from django.contrib.auth.views import PasswordResetConfirmView, PasswordResetView
from django.core.mail import send_mail
from django.db import transaction
from django.http import HttpResponseRedirect
from django.urls import reverse

from .models import User
from .registration import reserve_send


# 本地单进程开发时，SMTP 的耗时不应暴露邮箱是否存在。
mail_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix='password-reset')
logger = logging.getLogger(__name__)


def send_reset_email(address, link):
    try:
        sent = send_mail(
            f'{settings.SITE_NAME} 密码重置',
            '请在 30 分钟内打开以下链接设置新密码。重置成功后链接立即失效。\n\n'
            f'{link}\n\n'
            '请勿转发此链接。如果你没有申请找回密码，请忽略这封邮件。',
            None, [address],
        )
    except (OSError, ValueError):
        sent = 0
    if not sent:
        logger.warning('密码重置邮件发送失败，请检查 SMTP 服务。')


class VerifiedResetForm(PasswordResetForm):
    def get_users(self, email):
        # 父类已过滤停用账号和未设置可用密码的账号。
        return (user for user in super().get_users(email) if user.email_verified_at)

    def send_mail(self, subject_template_name, email_template_name, context,
                  from_email, to_email, html_email_template_name=None):
        path = reverse('password_reset_confirm', kwargs={
            'uidb64': context['uid'], 'token': context['token'],
        })
        mail_pool.submit(send_reset_email, to_email, settings.SITE_URL + path)


class ResetRequestView(PasswordResetView):
    template_name = 'home.html'
    form_class = VerifiedResetForm
    extra_context = {'reset_stage': 'request', 'panel_title': '找回密码'}

    def form_valid(self, form):
        email = form.cleaned_data['email'].lower()
        wait = reserve_send(email, self.request.META.get('REMOTE_ADDR'), purpose='reset')
        if wait or not settings.EMAIL_CONFIGURED:
            # 限流、未配置和无匹配账号都进入同一个提示页。
            return HttpResponseRedirect(self.get_success_url())
        return super().form_valid(form)


class NewPasswordForm(SetPasswordForm):
    def clean_new_password1(self):
        password = self.cleaned_data['new_password1']
        if check_password(password, self.user.password):
            raise forms.ValidationError('新密码不能与原密码相同。')
        return password

    def save(self, commit=True):
        user = super().save(commit=False)
        if commit:
            # 网站的 MySQL 账号只需更新密码这一列。
            user.save(update_fields=['password'])
        return user


class ResetConfirmView(PasswordResetConfirmView):
    template_name = 'home.html'
    form_class = NewPasswordForm
    extra_context = {'reset_stage': 'confirm', 'panel_title': '重置密码'}

    @transaction.atomic
    def dispatch(self, request, *args, **kwargs):
        return super().dispatch(request, *args, **kwargs)

    def get_user(self, uidb64):
        user = super().get_user(uidb64)
        if user and self.request.method == 'POST':
            # 在检查令牌之前加锁，并发提交同一链接也只能成功一次。
            user = User.objects.select_for_update().filter(pk=user.pk).first()
        if user and user.is_active and user.email and user.email_verified_at and user.has_usable_password():
            return user
        return None
