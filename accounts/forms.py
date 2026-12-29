#用户输入是否合法
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm

from .models import User


class LoginForm(AuthenticationForm):
    error_messages = {
        'invalid_login': '用户名或密码不正确，请重试。',
        'inactive': '该账号已停用。',
    }


class RegisterForm(UserCreationForm):
    class Meta(UserCreationForm.Meta):
        model = User
        fields = ('username',)
        error_messages = {'username': {'unique': '这个用户名已被使用，请换一个。'}}
