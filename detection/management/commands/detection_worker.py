import logging
from threading import Event, Thread
from time import monotonic

import psutil
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError, close_old_connections
from filelock import FileLock, Timeout

from detection import jobs

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = '串行执行图片与短视频任务，并定期回收过期文件和记录。'

    def add_arguments(self, parser):
        parser.add_argument('--once', action='store_true', help='执行一次清理，最多处理一个任务')
        parser.add_argument('--server-pid', type=int, help='开发服务器关闭后退出')

    def handle(self, *args, **options):
        stop = Event()
        if options['server_pid']:
            # 直接等待服务器进程退出。Windows 下阻塞读取 stdin 会卡住 NumPy 的首次加载。
            def watch_server():
                try:
                    psutil.Process(options['server_pid']).wait()
                except psutil.NoSuchProcess:
                    pass
                finally:
                    stop.set()

            Thread(target=watch_server, daemon=True).start()

        lock = FileLock(jobs.pending_dir() / 'worker.lock')
        while not stop.is_set():
            try:
                with lock.acquire(timeout=0):
                    self.work(stop, options['once'])
                    return
            except Timeout:
                if not options['server_pid']:
                    raise CommandError('本机已有检测进程在运行。')
                stop.wait(1)

    def work(self, stop, once):
        next_cleanup = 0
        unavailable = jobs.database_error()
        self.stdout.write(f'{settings.SITE_NAME} 检测进程已就绪。')
        while not stop.is_set():
            try:
                if monotonic() >= next_cleanup:
                    jobs.cleanup()
                    unavailable.unlink(missing_ok=True)
                    next_cleanup = monotonic() + 60
                worked = jobs.run_next()
                if once:
                    return
                if not worked:
                    stop.wait(1)
            except Exception as exc:
                if once:
                    raise
                if isinstance(exc, DatabaseError):
                    if not unavailable.exists():
                        logger.exception('检测队列无法读写数据库，请检查连接和检测表权限。')
                    unavailable.touch()
                    next_cleanup = 0
                else:
                    logger.exception('检测进程异常，稍后继续检查队列。')
                close_old_connections()
                stop.wait(5)
