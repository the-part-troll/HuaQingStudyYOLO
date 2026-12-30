from django import forms
from django.contrib.auth import authenticate
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.views.decorators.debug import sensitive_variables

from .models import User


class LoginForm(AuthenticationForm):
    error_messages = {
        'invalid_login': '用户名或密码不正确，请重试。',
        'inactive': '该账号已停用。',
    }


class EmailLoginForm(forms.Form):
    email = forms.EmailField(label='邮箱', max_length=254)
    password = forms.CharField(label='密码', strip=False, widget=forms.PasswordInput)

    def __init__(self, request, *args, **kwargs):
        self.request = request
        self.user_cache = None
        super().__init__(*args, **kwargs)

    @sensitive_variables()
    def clean(self):
        data = super().clean()
        if not (data.get('email') and data.get('password')):
            return data
        email = data['email'].lower()
        # 明确按已验证邮箱查找，不能把邮箱回退成同名的用户名。
        username = User.objects.filter(
            email=email, email_verified_at__isnull=False,
        ).values_list('username', flat=True).first()
        # 查不到也交给 Django 的认证后端处理，保持密码校验耗时接近。
        user = authenticate(self.request, username=username or '', password=data['password'])
        if not user or not user.is_active or not user.email_verified_at or user.email != email:
            raise forms.ValidationError('邮箱或密码不正确，请重试。')
        self.user_cache = user
        return data

    def get_user(self):
        return self.user_cache


class RegistrationEmailForm(forms.Form):
    email = forms.EmailField(label='邮箱', max_length=254)

    def clean_email(self):
        email = self.cleaned_data['email'].lower()
        if User.objects.filter(email=email).exists():
            raise forms.ValidationError('这个邮箱已注册，请直接登录。')
        return email


class RegisterForm(RegistrationEmailForm, UserCreationForm):
    code = forms.RegexField(
        label='邮箱验证码', regex=r'^[0-9]{6}$',
        error_messages={'invalid': '请输入 6 位数字验证码。'},
    )
    field_order = ('username', 'email', 'code', 'password1', 'password2')

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ('username', 'email')
        error_messages = {'username': {'unique': '这个用户名已被使用，请换一个。'}}
