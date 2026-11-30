"""
Vues pour le rôle ADMINISTRATEUR.
Gestion des utilisateurs, associations et catégories.
"""

from django.contrib import messages
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from .. import services
from ..decorators import role_required
from ..models import Categorie, Utilisateur


@role_required("admin")
def admin_utilisateurs(request):
    """Liste de tous les utilisateurs."""
    users = Utilisateur.objects.order_by("nom")
    return render(request, "core/admin/utilisateurs.html", {"users": users})


@role_required("admin")
def admin_associations(request):
    """Liste de toutes les associations."""
    associations = Utilisateur.objects.filter(role="association").select_related("profil_association").order_by("nom")
    return render(request, "core/admin/associations.html", {"items": associations})


@role_required("admin")
@require_POST
def admin_verifier_association(request, pk):
    """Vérifie ou refuse le profil d'une association."""
    try:
        services.verifier_association(pk, request.user, request.POST.get("statut", ""))
    except services.Introuvable:
        raise Http404("Profil d'association introuvable")
    except services.ActionRefusee as exc:
        messages.error(request, exc.message)
    else:
        messages.success(request, "Le statut de vérification de l'association a été mis à jour.")
    return redirect("admin_associations")


@role_required("admin")
def admin_categories(request):
    """Liste de toutes les catégories de dons."""
    return render(request, "core/admin/categories.html", {"categories": Categorie.objects.all()})
