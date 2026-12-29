from time import sleep

from django.http import JsonResponse, StreamingHttpResponse
from django.shortcuts import render


def home(request):
    return render(request, 'home.html')


def stream(request):
    def gen():
        for i in range(10):
            sleep(0.1)
            yield f"line {i}\n"
    return StreamingHttpResponse(gen(), content_type="text/plain")


def errorPage(request):
    resData={'msg':"啥也木有","code":404}
    return JsonResponse(resData)
