"""
Vues pour le rôle ADMINISTRATEUR.
Gestion des utilisateurs, associations, catégories et signalements ; suivi des livraisons et des stocks.
"""

from django.contrib import messages
from django.db.models import Q
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST
from django.utils.translation import gettext as _

from .. import services
from ..data import traduire_nom
from ..decorators import role_required
from ..forms import CategoryForm, ParametresForm
from ..models import Categorie, MouvementStock, Signalement, Utilisateur


@role_required("admin")
def admin_utilisateurs(request):
    """Liste de tous les utilisateurs."""
    users = services.comptes_avec_activite().order_by("nom")
    return render(request, "core/admin/utilisateurs.html", {"users": users, "roles": services.ROLES_INSCRIPTION})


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
@require_POST
def admin_changer_role(request, pk):
    """Change le rôle d'un compte qui n'a pas encore d'activité."""
    try:
        cible = services.changer_role(pk, request.POST.get("role", ""), request.user)
    except services.Introuvable:
        raise Http404("Utilisateur introuvable")
    except services.ActionRefusee as exc:
        messages.error(request, exc.message)
    else:
        messages.success(request, _("%(nom)s a maintenant le rôle « %(role)s ».")
                         % {"nom": cible.nom, "role": cible.get_role_display()})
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


@role_required("admin")
def admin_livraisons(request):
    """Toutes les livraisons de la plateforme, filtrables par état."""
    toutes = services.livraisons_supervisees(request.user)
    etats = [
        {"code": code, "label": label, "n": toutes.filter(services.ETATS_LIVRAISON[code]).count()}
        for code, label in (
            ("sans_livreur", _("Sans livreur")), ("en_cours", _("En cours")),
            ("a_relancer", _("À relancer")), ("livrees", _("Livrées")),
        )
    ]
    etat = request.GET.get("etat", "")
    q = request.GET.get("q", "").strip()
    livraisons = toutes
    if etat in services.ETATS_LIVRAISON:
        livraisons = livraisons.filter(services.ETATS_LIVRAISON[etat])
    else:
        etat = ""
    if q:
        livraisons = livraisons.filter(
            Q(don__titre__icontains=q) | Q(association__nom__icontains=q) | Q(livreur__nom__icontains=q))
    return render(request, "core/admin/livraisons.html", {
        "livraisons": livraisons, "etats": etats, "etat": etat, "q": q,
        "delai": services.lire_parametres().delai_relance_heures,
    })


@role_required("admin")
def admin_stock(request):
    """Stocks de toutes les associations, les stocks faibles d'abord (consultation)."""
    tous = services.stocks_supervises(request.user)
    stats = [
        {"label": _("Articles suivis"), "value": tous.count()},
        {"label": _("Stocks faibles"), "value": tous.filter(faible=True).count()},
        {"label": _("Associations concernées"),
         "value": tous.filter(faible=True).order_by().values("association").distinct().count()},
    ]
    association, categorie = request.GET.get("association", ""), request.GET.get("categorie", "")
    faible = request.GET.get("etat", "") == "faible"
    items = tous
    mouvements = MouvementStock.objects.select_related("stock", "stock__association", "don", "auteur")
    if association.isdigit():
        items = items.filter(association_id=int(association))
        mouvements = mouvements.filter(stock__association_id=int(association))
    if categorie.isdigit():
        items = items.filter(categorie_id=int(categorie))
        mouvements = mouvements.filter(stock__categorie_id=int(categorie))
    if faible:
        items = items.filter(faible=True)
    return render(request, "core/admin/stock.html", {
        "items": items, "stats": stats, "mouvements": mouvements[:15],
        "associations": Utilisateur.objects.filter(role="association").order_by("nom"),
        "categories": Categorie.objects.all(),
        "association": association, "categorie": categorie, "faible": faible,
    })


@role_required("admin")
def admin_parametres(request):
    """Réglages de la plateforme : poids du score de matching et délai de relance."""
    parametres = services.lire_parametres()
    form = ParametresForm(
        request.POST or None, initial={c: getattr(parametres, c) for c in services.CHAMPS_PARAMETRES})
    if request.method == "POST" and form.is_valid():
        try:
            services.modifier_parametres(request.user, **form.cleaned_data)
        except services.ActionRefusee as exc:
            form.add_error(None, exc.message)
        else:
            messages.success(request, _("Paramètres enregistrés."))
            return redirect("admin_parametres")
    return render(request, "core/admin/parametres.html", {"form": form, "parametres": parametres})


@role_required("admin")
@require_POST
def admin_parametres_defaut(request):
    """Remet les valeurs par défaut."""
    services.reinitialiser_parametres(request.user)
    messages.success(request, _("Les valeurs par défaut ont été rétablies."))
    return redirect("admin_parametres")
