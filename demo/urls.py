from django.urls import path

from .views import demo_start

urlpatterns = [
    path("", demo_start, name="demo_start"),
]
