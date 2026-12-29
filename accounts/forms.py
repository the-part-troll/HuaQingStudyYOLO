from django import forms
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm

from .models import User


class LoginForm(AuthenticationForm):
    error_messages = {
        'invalid_login': '用户名或密码不正确，请重试。',
        'inactive': '该账号已停用。',
    }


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
