from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    # 旧账号与后台创建的账号可以没有邮箱。注册表单会单独要求必填。
    email = models.EmailField('邮箱', unique=True, blank=True, null=True)
    email_verified_at = models.DateTimeField('邮箱验证时间', blank=True, null=True)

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
