"""注册时的短期凭据。会话存入 MySQL，验证码摘要只在本机缓存中保留五分钟。"""

import math
import secrets
import time

from django.conf import settings
from django.contrib.sessions.models import Session
from django.core.cache import cache
from django.core.mail import send_mail
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from django.views.decorators.debug import sensitive_variables

CODE_TTL = 300
RESEND_DELAY = 60
MAX_ATTEMPTS = 5
SESSION_KEY = 'registration'


def email_key(email):
    return salted_hmac('registration.email', email).hexdigest()


def resend_wait(email, purpose='signup'):
    if not email:
        return 0
    until = cache.get(f'{purpose}:cooldown:' + email_key(email.strip().lower()), 0)
    return max(0, math.ceil(until - time.time()))


def reserve_send(email, ip, *, purpose='signup'):
    """成功占用发信名额返回 0，否则返回需要等待的秒数。"""
    now = time.time()
    cooldown = f'{purpose}:cooldown:' + email_key(email)
    if not cache.add(cooldown, now + RESEND_DELAY, RESEND_DELAY):
        return max(1, resend_wait(email, purpose))

    # 同一 IP 每十分钟最多请求十封，防止轮换收件地址绕过冷却。
    counter = f'{purpose}:ip:{ip}:{int(now // 600)}'
    if not cache.add(counter, 1, 601) and cache.incr(counter) > 10:
        cache.delete(cooldown)
        return math.ceil(600 - now % 600)
    return 0


@sensitive_variables('code')
def send_code(session, email):
    code = f'{secrets.randbelow(1_000_000):06d}'
    try:
        sent = send_mail(
            f'{settings.SITE_NAME} 注册验证码',
            f'你的{settings.SITE_NAME}注册验证码是 {code}，5 分钟内有效。\n'
            '请在发起注册的浏览器中输入。请勿转发验证码。\n'
            '如果你没有申请注册，请忽略此邮件。',
            None, [email],
        )
    except (OSError, ValueError):
        sent = 0
    if not sent:
        cache.delete('signup:cooldown:' + email_key(email))
        return False

    # 同一邮箱只保留最新一份摘要。随机值把验证码绑定到发起请求的会话。
    nonce = secrets.token_hex(16)
    digest = salted_hmac('registration.code', nonce + code).hexdigest()
    cache.set('signup:code:' + email_key(email), digest, CODE_TTL)
    session[SESSION_KEY] = {'email': email, 'nonce': nonce, 'attempts': 0}
    return True


@sensitive_variables('code')
def consume_code(session_key, email, code):
    """与创建用户共用事务。锁定会话行，避免并发提交绕过次数限制。"""
    row = Session.objects.select_for_update().filter(
        session_key=session_key, expire_date__gt=timezone.now(),
    ).first()
    data = row.get_decoded() if row else {}
    challenge = data.get(SESSION_KEY)
    if not challenge or challenge['email'] != email:
        return '请先在当前浏览器为这个邮箱获取验证码。'

    expected = cache.get('signup:code:' + email_key(email))
    actual = salted_hmac('registration.code', challenge['nonce'] + code).hexdigest()
    error = None
    if not expected:
        error = '验证码已过期，请重新获取。'
    elif not constant_time_compare(expected, actual):
        challenge['attempts'] += 1
        remaining = MAX_ATTEMPTS - challenge['attempts']
        if remaining > 0:
            Session.objects.save(row.session_key, data, row.expire_date)
            return f'验证码不正确，还可尝试 {remaining} 次。'
        error = '验证码已失效，请重新获取。'

    del data[SESSION_KEY]
    Session.objects.save(row.session_key, data, row.expire_date)
    return error
