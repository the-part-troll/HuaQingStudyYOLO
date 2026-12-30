from time import sleep

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse, StreamingHttpResponse
from django.views.decorators.cache import never_cache


def site_context(request):
    return {'site_name': settings.SITE_NAME}


@never_cache
@login_required
def stream(request):
    def gen():
        for i in range(10):
            sleep(0.1)
            yield f"line {i}\n"
    return StreamingHttpResponse(gen(), content_type="text/plain")


def errorPage(request):
    resData={'msg':"啥也木有","code":404}
    return JsonResponse(resData)
