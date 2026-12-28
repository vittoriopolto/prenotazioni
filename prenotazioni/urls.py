from django.urls import include, path

from viaggi.admin import site

urlpatterns = [path("admin/", site.urls), path("", include("viaggi.urls"))]
