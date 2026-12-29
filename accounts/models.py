from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    # 旧账号与后台创建的账号可以没有邮箱。注册表单会单独要求必填。
    email = models.EmailField('邮箱', unique=True, blank=True, null=True)
    email_verified_at = models.DateTimeField('邮箱验证时间', blank=True, null=True)

    def save(self, *args, **kwargs):
        self.email = (self.email or '').strip().lower() or None
        super().save(*args, **kwargs)
