from django.http import HttpResponse
from django.http import JsonResponse
from django.http import StreamingHttpResponse
from time import sleep

def stream(request):
    def gen():
        for i in range(10):
            sleep(0.1)
            yield f"line {i}\n"

    return StreamingHttpResponse(gen(), content_type="text/plain")

def home(request):
    return HttpResponse("<h1>YOLO2222SYS</h1>nihao<p>欢迎来到 YOLO + Django 项目首页！</p>")

def demo(request):
    resData={'msg':"啥也木有","code":404}
    return JsonResponse(resData)