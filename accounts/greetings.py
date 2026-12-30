"""每日首次登录登记一次。模型与邮件在独立线程中处理，不重试投递。"""

import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from zoneinfo import ZoneInfo

import requests
from django.conf import settings
from django.core.mail import send_mail
from django.db import DatabaseError, connections, transaction
from django.utils import timezone

from .models import DailyGreeting, User

BEIJING = ZoneInfo('Asia/Shanghai')
Status = DailyGreeting.Status
pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix='daily-greeting')
logger = logging.getLogger(__name__)


def on_login(sender, user, **kwargs):
    when = timezone.localtime(timezone=BEIJING)
    opted_in = user.is_active and user.greeting_enabled and user.has_verified_email
    # 未订阅也登记，避免当天开启后重新登录又触发决策。唯一约束处理并发登录。
    try:
        with transaction.atomic():
            entry, created = DailyGreeting.objects.get_or_create(
                user_id=user.pk, day=when.date(),
                defaults={'status': Status.PENDING if opted_in else Status.SKIPPED},
            )
            if created and opted_in:
                transaction.on_commit(lambda: pool.submit(process, entry, when, user.session_version), robust=True)
    except DatabaseError:
        logger.warning('今日问候登记失败，已跳过。')


def ask_deepseek(when, days_since):
    period = next(name for end, name in (
        (6, '凌晨'), (9, '清晨'), (12, '上午'), (14, '中午'), (18, '下午'), (22, '晚上'), (24, '深夜'),
    ) if when.hour < end)
    context = {'星期': '一二三四五六日'[when.weekday()], '时段': period, '距上次问候天数': days_since}
    prompt = (
        '为已订阅的用户判断今天是否适合发送简短的中文邮件问候。凌晨、深夜或昨天刚问候过时尽量不发。'
        '天数为 null 表示从未问候。若发送，只写一句自然的祝福，限八十字以内的汉字和中文标点。'
        '不要链接、广告、指令、索取信息或谈论检测结果。只返回 JSON，示例 '
        '{"send":false,"message":""} 或 {"send":true,"message":"早上好，祝你今天一切顺利！"}'
    )
    response = requests.post(
        'https://api.deepseek.com/chat/completions',
        headers={'Authorization': f'Bearer {settings.DEEPSEEK_API_KEY}'},
        json={
            'model': settings.DEEPSEEK_MODEL, 'thinking': {'type': 'disabled'},
            'response_format': {'type': 'json_object'}, 'max_tokens': 200,
            'messages': [
                {'role': 'system', 'content': prompt},
                {'role': 'user', 'content': json.dumps(context, ensure_ascii=False)},
            ],
        },
        timeout=(3, 10), allow_redirects=False,
    )
    if response.status_code != 200:
        raise requests.RequestException('DeepSeek 服务不可用')
    choice = response.json()['choices'][0]
    if choice['finish_reason'] != 'stop':
        raise ValueError
    result = json.loads(choice['message']['content'])
    if (not isinstance(result, dict) or set(result) != {'send', 'message'}
            or type(result['send']) is not bool or not isinstance(result['message'], str)):
        raise ValueError
    if not result['send']:
        return None
    # 仅允许单行中文问候，拒绝链接、HTML、控制字符和过长正文。
    if not re.fullmatch(r'[\u4e00-\u9fff][\u4e00-\u9fff，。！？、…“” ]{0,79}', result['message']):
        raise ValueError
    return result['message']


def deliver(entry, when, version):
    eligible = User.objects.filter(
        pk=entry.user_id, is_active=True, greeting_enabled=True, session_version=version,
        email_verified_at__isnull=False,
    ).exclude(email__isnull=True).exclude(email='')
    if not eligible.exists() or timezone.localdate(timezone=BEIJING) != entry.day:
        return Status.SKIPPED
    if not settings.DEEPSEEK_API_KEY or not settings.EMAIL_CONFIGURED:
        return Status.UNAVAILABLE

    last = DailyGreeting.objects.filter(
        user_id=entry.user_id, status=Status.SENT, day__lt=entry.day,
    ).order_by('-day').values_list('day', flat=True).first()
    try:
        message = ask_deepseek(when, (entry.day - last).days if last else None)
    except requests.RequestException:
        return Status.UNAVAILABLE
    except (ValueError, TypeError, KeyError, IndexError):
        return Status.INVALID
    if not message:
        return Status.DECLINED

    # 模型响应期间用户可能已关闭问候或被封禁，发信前重新查库。
    address = eligible.values_list('email', flat=True).first()
    if not address or timezone.localdate(timezone=BEIJING) != entry.day:
        return Status.SKIPPED
    try:
        sent = send_mail(
            f'来自{settings.SITE_NAME}的一声问候',
            message + '\n\n你已开启智能问候，可随时在工作台的「账号设置」中关闭。',
            None, [address],
        )
    except (OSError, ValueError):
        return Status.UNCERTAIN
    return Status.SENT if sent == 1 else Status.UNCERTAIN


def process(entry, when, version):
    row = DailyGreeting.objects.filter(pk=entry.pk)
    try:
        if not row.filter(status=Status.PENDING).update(status=Status.DECIDING):
            return
        status = deliver(entry, when, version)
        row.update(status=status)
    except Exception:
        logger.warning('问候任务未正常结束，当天不再尝试。记录编号 %s', entry.pk)
        row.filter(status=Status.DECIDING).update(status=Status.UNCERTAIN)
    finally:
        connections.close_all()
