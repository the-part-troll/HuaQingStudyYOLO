from django.contrib.auth.models import AbstractUser


class User(AbstractUser):
    """保留 Django 默认用户字段，后续可在这里添加业务字段。"""
