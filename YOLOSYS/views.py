from django.http import HttpResponse


def home(request):
    return HttpResponse("<h1>YOLOSYS</h1><p>欢迎来到 YOLO + Django 项目首页！</p>")
