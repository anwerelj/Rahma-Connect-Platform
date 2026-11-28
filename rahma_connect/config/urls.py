"""
Point d'entrée des URLs du projet.

- /            : application web (templates Django), voir core/urls.py
- /api/        : API REST + JWT pour l'application mobile, voir core/api/urls.py
- /django-admin/ : interface d'administration technique de Django (développeurs)
"""

from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("api/", include("core.api.urls")),
    path("django-admin/", admin.site.urls),
    path("", include("core.urls")),
]
