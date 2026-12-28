"""Autorise l'app ouverte dans un navigateur (Expo web) à appeler l'API (CORS)."""

from django.conf import settings
from django.http import HttpResponse
from django.utils.cache import patch_vary_headers


class CorsApiMiddleware:
    """Uniquement pour /api/. L'authentification se fait par jeton : aucun cookie n'est autorisé.

    CORS_ORIGINS : adresses autorisées, ou "*" (valeur par défaut avec DEBUG=True seulement).
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        origine = request.headers.get("Origin")
        autorisee = origine and request.path.startswith("/api/") and (
            "*" in settings.CORS_ORIGINS or origine in settings.CORS_ORIGINS)
        if not autorisee:
            return self.get_response(request)
        if request.method == "OPTIONS" and "Access-Control-Request-Method" in request.headers:
            reponse = HttpResponse(status=204)
            reponse["Access-Control-Allow-Methods"] = "GET, POST, PATCH, DELETE, OPTIONS"
            reponse["Access-Control-Allow-Headers"] = "authorization, content-type, accept, accept-language"
            reponse["Access-Control-Max-Age"] = "600"
        else:
            reponse = self.get_response(request)
        reponse["Access-Control-Allow-Origin"] = origine
        patch_vary_headers(reponse, ["Origin"])
        return reponse
