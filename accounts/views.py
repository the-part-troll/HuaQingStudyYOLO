from django.conf import settings
from django.contrib.auth import login
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_POST

from . import registration
from .forms import EmailLoginForm, LoginForm, RegisterForm, RegistrationEmailForm
from .models import User

MAX_FAILURES = 5
FAILURE_WINDOW = 5 * 60


class LoginLimit:
    """首页和管理后台按来源 IP 共用同一份登录失败计数。"""

    def __init__(self, request):
        self.key = f"login-failures:{request.META.get('REMOTE_ADDR')}"

    def blocked(self):
        return cache.get(self.key, 0) >= MAX_FAILURES

    def failed(self):
        if not cache.add(self.key, 1, FAILURE_WINDOW):
            try:
                cache.incr(self.key)
            except ValueError:  # 计数在两次缓存操作之间过期
                cache.add(self.key, 1, FAILURE_WINDOW)

    def reset(self):
        cache.delete(self.key)


@never_cache
@require_POST
def send_registration_code(request):
    if request.user.is_authenticated:
        return JsonResponse({'message': '请先退出当前账号。'}, status=403)
    form = RegistrationEmailForm(request.POST)
    if not form.is_valid():
        return JsonResponse({'message': form.errors['email'][0]}, status=400)
    if not settings.EMAIL_CONFIGURED:
        return JsonResponse({'message': '邮件服务尚未配置，请联系管理员。'}, status=503)

    email = form.cleaned_data['email']
    wait = registration.reserve_send(email, request.META.get('REMOTE_ADDR'))
    if wait:
        return JsonResponse({
            'message': '发送过于频繁，请稍后再试。', 'retry_after': wait,
        }, status=429, headers={'Retry-After': str(wait)})
    if not registration.send_code(request.session, email):
        return JsonResponse({'message': '邮件发送失败，请稍后重试。'}, status=503)
    return JsonResponse({
        'message': '验证码已发送，5 分钟内有效。', 'retry_after': registration.RESEND_DELAY,
    })


def create_account(request, form):
    try:
        with transaction.atomic():
            error = registration.consume_code(
                request.session.session_key, form.cleaned_data['email'], form.cleaned_data['code'],
            )
            if error:
                form.add_error('code', error)
                return None
            form.instance.email_verified_at = timezone.now()
            user = form.save()
    except IntegrityError:
        # 两个请求可能同时通过表单校验，唯一索引是最后一道检查。
        if User.objects.filter(email=form.cleaned_data['email']).exists():
            form.add_error('email', '这个邮箱已注册，请直接登录。')
        elif User.objects.filter(username=form.cleaned_data['username']).exists():
            form.add_error('username', '这个用户名已被使用，请换一个。')
        else:
            raise
        return None
    # 登录会保留匿名会话内容，同步移除本次请求中缓存的验证码信息。
    request.session.pop(registration.SESSION_KEY, None)
    return user


@never_cache
@sensitive_post_parameters('password', 'password1', 'password2', 'code')
@require_http_methods(['GET', 'POST'])
def home(request):
    if request.user.is_authenticated:
        return render(request, 'home.html')

    data = request.POST if request.method == 'POST' else None
    mode = (data if data is not None else request.GET).get('action')
    if mode not in ('login', 'email_login', 'register'):
        mode = 'login'
    limit = LoginLimit(request)
    blocked = data is not None and mode != 'register' and limit.blocked()
    forms = {
        'login': LoginForm(request, data if mode == 'login' and not blocked else None,
                           auto_id='login_%s'),
        'email_login': EmailLoginForm(request, data if mode == 'email_login' and not blocked else None,
                                      auto_id='email_login_%s'),
        'register': RegisterForm(data if mode == 'register' else None, auto_id='register_%s'),
    }
    form = forms[mode]

    if mode == 'register':
        if form.is_valid():
            user = create_account(request, form)
            if user:
                login(request, user)
                return redirect(settings.LOGIN_REDIRECT_URL)
    elif form.is_valid():
        limit.reset()
        login(request, form.get_user())
        if data.get('remember'):
            request.session.set_expiry(settings.SESSION_COOKIE_AGE)
        return redirect(settings.LOGIN_REDIRECT_URL)

    elif form.is_bound:
        limit.failed()

    return render(request, 'home.html', {
        'forms': forms,
        'active': mode,
        'blocked': blocked,
        'resend_wait': registration.resend_wait(data.get('email')) if mode == 'register' and data else 0,
    }, status=429 if blocked else 200)
