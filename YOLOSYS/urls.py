"""
URL configuration for YOLOSYS project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.1/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib.auth.views import LogoutView, PasswordResetCompleteView, PasswordResetDoneView
from django.templatetags.static import static
from django.urls import path
from django.views.generic import RedirectView

from accounts.admin import site
from accounts.password_reset import ResetConfirmView, ResetRequestView
from accounts.views import account_settings, home, send_registration_code
from detection import camera
from detection import views as detection
from . import views

urlpatterns = [
    path('', home, name='home'),
    path('dashboard/', detection.dashboard, name='dashboard'),
    path('dashboard/settings/', account_settings, name='account_settings'),
    path('dashboard/camera/', camera.page, name='camera'),
    path('dashboard/camera/start/', camera.start, name='camera_start'),
    path('dashboard/camera/<uuid:pk>/frame/', camera.frame, name='camera_frame'),
    path('dashboard/camera/<uuid:pk>/stop/', camera.stop, name='camera_stop'),
    path('dashboard/records/', detection.records, name='detection_records'),
    path('dashboard/records/<uuid:pk>/', detection.detail, name='detection_detail'),
    path('dashboard/records/<uuid:pk>/status/', detection.status, name='detection_status'),
    path('dashboard/records/<uuid:pk>/retry/', detection.retry, name='detection_retry'),
    path('dashboard/records/<uuid:pk>/image/', detection.result_file, name='detection_image'),
    path('dashboard/records/<uuid:pk>/video/', detection.result_file, {'kind': 'video'}, name='detection_video'),
    path('register/code/', send_registration_code, name='send_registration_code'),
    path('password-reset/', ResetRequestView.as_view(), name='password_reset'),
    path('password-reset/sent/', PasswordResetDoneView.as_view(
        template_name='home.html', extra_context={'reset_stage': 'sent', 'panel_title': '查收邮件'},
    ), name='password_reset_done'),
    path('reset/<uidb64>/<token>/', ResetConfirmView.as_view(), name='password_reset_confirm'),
    path('reset/complete/', PasswordResetCompleteView.as_view(
        template_name='home.html', extra_context={'reset_stage': 'complete', 'panel_title': '重置成功'},
    ), name='password_reset_complete'),
    path('logout/', LogoutView.as_view(), name='logout'),
    path('favicon.ico', RedirectView.as_view(url=static('flame.png'))),
    path('error', views.errorPage, name="错误返回网页"),
    path('streamTest', views.stream, name='流式输出测试网页'),
    path('admin/', site.urls),
]
