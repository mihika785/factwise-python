from django.urls import path

from planner.views import ROUTES, make_view

urlpatterns = [path(route, make_view(service, method, verb)) for route, service, method, verb in ROUTES]
