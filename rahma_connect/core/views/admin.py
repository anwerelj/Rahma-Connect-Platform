"""
Vues pour le rôle ADMINISTRATEUR.
Gestion des utilisateurs, associations, catégories et signalements.
"""

from django.contrib import messages
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST
from django.utils.translation import gettext as _

from .. import services
from ..data import traduire_nom
from ..decorators import role_required
from ..forms import CategoryForm
from ..models import Categorie, Signalement, Utilisateur


@role_required("admin")
def admin_utilisateurs(request):
    """Liste de tous les utilisateurs."""
    users = Utilisateur.objects.order_by("nom")
    return render(request, "core/admin/utilisateurs.html", {"users": users})


@role_required("admin")
@require_POST
def admin_toggle_utilisateur(request, pk):
    """Bloque ou débloque un compte utilisateur."""
    try:
        cible = services.basculer_statut_utilisateur(pk, request.user)
    except services.Introuvable:
        raise Http404("Utilisateur introuvable")
    except services.ActionRefusee as exc:
        messages.error(request, exc.message)
    else:
        texte = _("Le compte de %(nom)s a été réactivé.") if cible.is_active else _("Le compte de %(nom)s a été bloqué.")
        messages.success(request, texte % {"nom": cible.nom})
    return redirect("admin_utilisateurs")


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
        messages.success(request, _("Le statut de vérification de l'association a été mis à jour."))
    return redirect("admin_associations")


@role_required("admin")
def admin_categories(request):
    """Liste et création de catégories de dons."""
    form = CategoryForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            services.creer_categorie(
                request.user,
                nom=form.cleaned_data["nom"],
                description=form.cleaned_data["description"],
            )
        except services.ActionRefusee as exc:
            form.add_error("nom", exc.message)
        else:
            messages.success(request, _("Catégorie ajoutée."))
            return redirect("admin_categories")
    return render(request, "core/admin/categories.html", {
        "categories": Categorie.objects.all(),
        "form": form,
    })


@role_required("admin")
@require_POST
def admin_toggle_categorie(request, pk):
    """Active ou désactive une catégorie."""
    try:
        cat = services.basculer_categorie(pk, request.user)
    except services.Introuvable:
        raise Http404("Catégorie introuvable")
    else:
        texte = _("La catégorie « %(nom)s » a été activée.") if cat.active else _("La catégorie « %(nom)s » a été désactivée.")
        messages.success(request, texte % {"nom": traduire_nom(cat.nom)})
    return redirect("admin_categories")


@role_required("admin")
def admin_signalements(request):
    """Liste des signalements à traiter par l'administrateur."""
    statut = request.GET.get("statut", "")
    items = Signalement.objects.select_related("auteur", "don", "demande", "traite_par")
    if statut in Signalement.Statut.values:
        items = items.filter(statut=statut)
    return render(request, "core/admin/signalements.html", {
        "items": items,
        "status_filter": statut,
        "statuses": Signalement.Statut.choices,
    })


@role_required("admin")
@require_POST
def admin_traiter_signalement(request, pk):
    """Fait avancer le statut d'un signalement."""
    try:
        services.traiter_signalement(pk, request.user, request.POST.get("statut", ""))
    except services.Introuvable:
        raise Http404("Signalement introuvable")
    except services.ActionRefusee as exc:
        messages.error(request, exc.message)
    else:
        messages.success(request, _("Signalement mis à jour."))
    return redirect("admin_signalements")
