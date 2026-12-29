#用户提交数据后的处理
from django.conf import settings
from django.contrib.auth import login
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from .forms import LoginForm, RegisterForm
from .models import User

MAX_FAILURES = 5
FAILURE_WINDOW = 5 * 60


@never_cache
@sensitive_post_parameters('password', 'password1', 'password2')
@require_http_methods(['GET', 'POST'])
def home(request):
    if request.user.is_authenticated:
        return render(request, 'home.html')

    data = request.POST if request.method == 'POST' else None
    register = (data if data is not None else request.GET).get('action') == 'register'
    # 本地开发用 Django 进程内缓存，按来源 IP 限制短时间内的登录失败次数。
    key = f"login-failures:{request.META.get('REMOTE_ADDR')}"
    blocked = data is not None and not register and cache.get(key, 0) >= MAX_FAILURES
    signin = LoginForm(request, data=None if register or blocked else data, auto_id='login_%s')
    signup = RegisterForm(data if register else None, auto_id='register_%s')

    if signup.is_valid():
        try:
            with transaction.atomic():
                user = signup.save()
        except IntegrityError:
            # 两个请求可能在用户名校验通过后同时提交。
            if not User.objects.filter(username=signup.cleaned_data['username']).exists():
                raise
            signup.add_error('username', '这个用户名已被使用，请换一个。')
        else:
            login(request, user)
            return redirect(settings.LOGIN_REDIRECT_URL)

    if signin.is_valid():
        cache.delete(key)
        login(request, signin.get_user())
        if data.get('remember'):
            request.session.set_expiry(settings.SESSION_COOKIE_AGE)
        return redirect(settings.LOGIN_REDIRECT_URL)

    if signin.is_bound:
        if not cache.add(key, 1, FAILURE_WINDOW):
            cache.incr(key)

    return render(request, 'home.html', {
        'forms': {'login': signin, 'register': signup},
        'active': 'register' if register else 'login',
        'blocked': blocked,
    }, status=429 if blocked else 200)
