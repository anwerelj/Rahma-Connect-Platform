from functools import wraps

from django.contrib import messages
from django.contrib.auth.views import redirect_to_login
from django.shortcuts import redirect
from django.utils.translation import gettext as _


def role_required(*roles):
    """Réserve une vue aux rôles donnés (l'administrateur a tous les droits)."""
    def decorator(view_function):
        @wraps(view_function)
        def wrapper(request, *args, **kwargs):
            user = request.user
            if not user.is_authenticated:
                messages.info(request, _("Connectez-vous pour accéder à cette page."))
                return redirect_to_login(request.get_full_path())

            if not user.has_role(*roles):
                messages.error(request, _("Votre rôle n'a pas accès à cette page."))
                return redirect("dashboard")

            return view_function(request, *args, **kwargs)
        return wrapper
    return decorator


# Raccourci pour les pages qui nécessitent juste d'être connecté,
# peu importe le rôle.
ALL_ROLES = ("donateur", "association", "beneficiaire", "logistique", "admin")
login_required = role_required(*ALL_ROLES)
