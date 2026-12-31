"""Compose 启动时执行一次。网站与检测进程均使用权限受限的账号。"""

import os
import secrets
from pathlib import Path

import django
from django.conf import settings
from django.core.management import call_command
from django.db import connection

CONFIG = Path('/run/yolosys')
MYSQL = Path('/run/mysql-init')
APP_UID = 10001

# 仅授予当前功能使用的表和更新字段。
GRANTS = {
    'accounts_user': 'SELECT, INSERT, UPDATE (password, last_login, is_active, session_version, greeting_enabled)',
    'accounts_dailygreeting': 'SELECT, INSERT, UPDATE (status)',
    'django_session': 'SELECT, INSERT, UPDATE, DELETE',
    'django_admin_log': 'SELECT, INSERT',
    'django_content_type': 'SELECT',
    'detection_detectionrecord': 'SELECT, INSERT, UPDATE, DELETE',
    'detection_firemodel': 'SELECT, UPDATE (code, sha256, threshold_percent)',
}


def prepare_files():
    for name in ('django-key', 'db-password'):
        path = CONFIG / name
        if not path.exists():
            with path.open('x', encoding='ascii') as file:
                file.write(secrets.token_urlsafe(48))
        if not path.stat().st_size:
            raise RuntimeError(f'配置文件 {name} 为空，请检查配置卷。')
        path.chmod(0o600)
        os.chown(path, APP_UID, APP_UID)

    results = Path('/app/private/results')
    (results / '.jobs').mkdir(exist_ok=True)
    for path in (results, results / '.jobs'):
        os.chown(path, APP_UID, APP_UID)


def main():
    os.umask(0o077)
    prepare_files()
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'YOLOSYS.settings')
    database = settings.DATABASES['default']
    password = database['PASSWORD']
    # 仅此进程可挂载 MySQL 的本地套接字和初始化凭据。
    database.update(HOST=str(MYSQL / 'mysqld.sock'), USER='root',
                    PASSWORD=(MYSQL / 'root-password').read_text().strip())
    django.setup()
    call_command('migrate', interactive=False, verbosity=0)
    with connection.cursor() as cursor:
        cursor.execute("CREATE USER IF NOT EXISTS 'yolosys_app'@'%%' IDENTIFIED BY %s", [password])
        for table, access in GRANTS.items():
            cursor.execute(f"GRANT {access} ON yolosys.{table} TO 'yolosys_app'@'%'")

    # 只在首次设置时创建管理员。重新部署不会重置密码或提升已有账号的权限。
    from django.contrib.auth.password_validation import validate_password
    from accounts.models import User

    admin_password = os.environ.get('DJANGO_SUPERUSER_PASSWORD')
    if admin_password and not User.objects.filter(username='admin').exists():
        validate_password(admin_password, User(username='admin'))
        User.objects.create_superuser('admin', password=admin_password)
    print('火眼金壶数据库已就绪。')


if __name__ == '__main__':
    main()
