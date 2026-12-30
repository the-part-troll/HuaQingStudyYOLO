#!/usr/bin/env python
"""Django's command-line utility for administrative tasks."""
import os
import subprocess
import sys


def main():
    """Run administrative tasks."""
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'YOLOSYS.settings')
    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:
        raise ImportError(
            "Couldn't import Django. Are you sure it's installed and "
            "available on your PYTHONPATH environment variable? Did you "
            "forget to activate a virtual environment?"
        ) from exc
    # 开发环境保持一条 runserver 命令。自动重载时只由真正提供网页的进程启动检测。
    if (sys.argv[1:2] == ['runserver'] and '--help' not in sys.argv
            and (os.environ.get('RUN_MAIN') == 'true' or '--noreload' in sys.argv)):
        subprocess.Popen(
            [sys.executable, os.path.abspath(__file__), 'detection_worker', '--server-pid', str(os.getpid())],
            stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
    execute_from_command_line(sys.argv)


if __name__ == '__main__':
    main()
