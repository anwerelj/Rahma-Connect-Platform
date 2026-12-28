"""URLs du projet : / → web, /api/ → API REST, /api/mobile/ → application Expo, /django-admin/ → admin."""

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

from core.views.common import changer_langue

urlpatterns = [
    path("api/mobile/", include("mobile_api.urls")),  # application Expo
    path("api/", include("core.api.urls")),
    path("django-admin/", admin.site.urls),
    path("langue/", changer_langue, name="set_language"),
    path("", include("core.urls")),
]

if settings.DEBUG:  # en production, /media/ est servi par le serveur web
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
