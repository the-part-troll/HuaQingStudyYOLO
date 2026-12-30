from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    # 旧账号与后台创建的账号可以没有邮箱。注册表单会单独要求必填。
    email = models.EmailField('邮箱', unique=True, blank=True, null=True)
    email_verified_at = models.DateTimeField('邮箱验证时间', blank=True, null=True)
    session_version = models.PositiveIntegerField(default=0, editable=False)
    greeting_enabled = models.BooleanField('接收智能问候', default=False)

    @property
    def is_manager(self):
        return self.is_active and self.is_staff and self.is_superuser

    @property
    def has_verified_email(self):
        return bool(self.email and self.email_verified_at)

    def _get_session_auth_hash(self, secret=None):
        # 兼容从未被封禁的旧会话。状态变更后，旧设备即使在解封后才访问也会失效。
        digest = super()._get_session_auth_hash(secret)
        return f'{digest}:{self.session_version}' if self.session_version else digest

    def save(self, *args, **kwargs):
        self.email = (self.email or '').strip().lower() or None
        # 邮箱验证只对当时的地址有效。单独更新密码或登录时间时无需查库。
        fields = kwargs.get('update_fields')
        if self.email_verified_at and not self._state.adding and (fields is None or 'email' in fields):
            if not type(self).objects.filter(pk=self.pk, email=self.email).exists():
                self.email_verified_at = None
                if fields is not None:
                    kwargs['update_fields'] = {*fields, 'email_verified_at'}
        super().save(*args, **kwargs)


class DailyGreeting(models.Model):
    class Status(models.TextChoices):
        SKIPPED = 'skipped', '已跳过'
        PENDING = 'pending', '等待处理'
        DECIDING = 'deciding', '判断中'
        DECLINED = 'declined', '今日不发送'
        UNAVAILABLE = 'unavailable', '服务不可用'
        INVALID = 'invalid', '内容不合规'
        UNCERTAIN = 'uncertain', '投递未确认'
        SENT = 'sent', '已发送'

    user = models.ForeignKey(User, on_delete=models.CASCADE)
    day = models.DateField()  # 登录时的北京时间日期
    status = models.CharField(max_length=12, choices=Status)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['user', 'day'], name='one_greeting_per_user_day'),
        ]
