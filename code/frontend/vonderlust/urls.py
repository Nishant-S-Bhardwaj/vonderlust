from django.conf import settings
from django.http import JsonResponse
from django.urls import path
from django.views.generic import TemplateView


class IndexView(TemplateView):
    template_name = "index.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["app_config"] = {"apiBase": settings.API_BASE_URL.rstrip("/")}
        return context


def healthz(_request):
    return JsonResponse({"status": "ok", "service": "frontend"})


urlpatterns = [
    path("", IndexView.as_view(), name="home"),
    path("healthz", healthz),
]
