from django.http import JsonResponse
from django.http import StreamingHttpResponse
from time import sleep










def stream(request):
    def gen():
        for i in range(10):
            sleep(0.1)
            yield f"line {i}\n"
    return StreamingHttpResponse(gen(), content_type="text/plain")

def errorPage(request):
    resData={'msg':"啥也木有","code":404}
    return JsonResponse(resData)