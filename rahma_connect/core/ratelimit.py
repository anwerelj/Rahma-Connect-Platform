"""Limitation du nombre de tentatives par IP pour les pages web sensibles."""

from django.conf import settings
from django.core.cache import cache
from django.utils.translation import gettext_lazy as _


def _cle(request, scope):
    ip = request.META.get("REMOTE_ADDR", "inconnue")
    return f"ratelimit:{scope}:{ip}"


def _regle(scope):
    return settings.RATE_LIMITS[scope]  # (nombre max, période en secondes)


def est_bloque(request, scope):
    """True si l'adresse IP a atteint la limite pour ce scope."""
    limite, _ = _regle(scope)
    return cache.get(_cle(request, scope), 0) >= limite


def enregistrer_tentative(request, scope):
    """Compte une tentative ; le compteur expire après la période."""
    _, periode = _regle(scope)
    cle = _cle(request, scope)
    if cache.add(cle, 1, timeout=periode):
        return
    try:
        cache.incr(cle)
    except ValueError:  # expirée entre-temps
        cache.set(cle, 1, timeout=periode)


def reinitialiser(request, scope):
    cache.delete(_cle(request, scope))


MESSAGE = _("Trop de tentatives. Veuillez réessayer dans quelques minutes.")
