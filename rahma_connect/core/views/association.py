"""
Vues pour le rôle ASSOCIATION.
Gestion des demandes, besoins, dons disponibles, stock et distribution.
"""

from django.contrib import messages
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from django.utils.translation import gettext as _

from .. import data as db
from .. import services
from ..decorators import role_required
from ..forms import NeedForm, StockForm
from ..models import Besoin, DemandeAide, Don, MouvementStock, Reservation, Stock
from .common import _avec_distance


def _scope(qs, user, field="association"):
    """L'administrateur voit tout ; une association ne voit que ses données."""
    return qs if user.is_admin else qs.filter(**{field: user})


@role_required("association")
def donations_list(request):
    """Liste des dons disponibles à réserver."""
    donations = services.dons_disponibles().select_related("categorie", "donateur")
    cat = request.GET.get("categorie", "")
    q = request.GET.get("q", "").strip()
    sort = request.GET.get("tri", "recent")
    if cat.isdigit():
        donations = donations.filter(categorie_id=int(cat))
    if q:
        donations = donations.filter(Q(titre__icontains=q) | Q(description__icontains=q))
    donations = _avec_distance(donations, request.user)
    if sort == "distance":
        # Les dons sans coordonnées passent en dernier.
        donations.sort(key=lambda d: (d.distance_km is None, d.distance_km or 0))
    return render(request, "core/association/dons_liste.html", {
        "donations": donations, "categories": db.categories_actives(),
        "selected_cat": cat, "q": q, "sort": sort,
        "carte": services.carte_dons(donations, request.user),
    })


@role_required("association")
def asso_demandes(request):
    """Tableau de gestion des demandes d'aide (BF3).

    En attente : toutes, triées par urgence. Suivies / historique : uniquement
    celles traitées par cette association.
    """
    verifiee = services.association_verifiee(request.user)
    mine = _scope(DemandeAide.objects.select_related("categorie", "beneficiaire"), request.user)
    S = DemandeAide.Statut
    return render(request, "core/association/demandes.html", {
        "verifiee": verifiee,
        "pending": services.demandes_en_attente().select_related("categorie", "beneficiaire") if verifiee else [],
        "validated": mine.filter(statut__in=(S.VALIDE, S.DON_TROUVE, S.EN_LIVRAISON)),
        "closed": mine.filter(statut__in=(S.REFUSE, S.RECU)),
    })


@role_required("association")
def asso_demande_dons(request, pk):
    """Trouver un don pour une demande validée, puis le réserver pour elle."""
    demande = get_object_or_404(
        _scope(DemandeAide.objects.select_related("categorie", "beneficiaire"), request.user), pk=pk,
    )
    if request.method == "POST":
        try:
            don_id = int(request.POST.get("don", ""))
            services.reserver_don(don_id, request.user, demande=demande)
        except ValueError:
            messages.error(request, _("Don invalide."))
        except services.Introuvable:
            messages.error(request, _("Ce don n'existe plus."))
        except services.ActionRefusee as exc:
            messages.error(request, exc.message)
        else:
            messages.success(request, _("Don réservé pour cette demande. Le donateur doit maintenant confirmer."))
            return redirect("demande_detail", pk=demande.pk)
    peut_reserver = demande.statut == DemandeAide.Statut.VALIDE and not Reservation.objects.filter(
        demande=demande, statut__in=Reservation.ACTIVES).exists()
    return render(request, "core/association/demande_dons.html", {
        "demande": demande,
        "donations": services.dons_compatibles(demande) if peut_reserver else [],
        "peut_reserver": peut_reserver,
    })


@role_required("association")
def asso_beneficiaires(request):
    """Personnes accompagnées par l'association, avec recherche."""
    q = request.GET.get("q", "").strip()
    return render(request, "core/association/beneficiaires.html", {
        "verifiee": services.association_verifiee(request.user),
        "beneficiaires": services.beneficiaires_suivis(request.user, q), "q": q,
    })


@role_required("association")
def asso_beneficiaire_detail(request, pk):
    """Fiche d'une personne accompagnée : coordonnées et demandes traitées par l'association."""
    beneficiaire = get_object_or_404(services.beneficiaires_suivis(request.user), pk=pk)
    return render(request, "core/association/beneficiaire_detail.html", {
        "beneficiaire": beneficiaire,
        "profil": getattr(beneficiaire, "profil_beneficiaire", None),
        "demandes": services.demandes_du_beneficiaire(request.user, beneficiaire),
    })


CHAMPS_BESOIN = services.CHAMPS_BESOIN_MODIFIABLES


@role_required("association")
def asso_besoins(request):
    """Liste des besoins déclarés par l'association (BF4)."""
    return render(request, "core/association/besoins.html", {"needs": services.besoins_visibles(request.user)})


@role_required("association")
def asso_besoin_nouveau(request):
    """Formulaire pour déclarer un nouveau besoin."""
    form = NeedForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        if request.user.is_admin:
            messages.error(request, _("Un besoin doit être déclaré depuis un compte association."))
        else:
            services.creer_besoin(request.user, **{c: form.cleaned_data[c] for c in CHAMPS_BESOIN})
            messages.success(request, _("Besoin enregistré."))
            return redirect("asso_besoins")
    return render(request, "core/association/besoin_form.html", {"form": form})


@role_required("association")
def asso_besoin_detail(request, pk):
    """Détail d'un besoin : quantités couvertes et dons réservés."""
    besoin = get_object_or_404(services.besoins_visibles(request.user), pk=pk)
    return render(request, "core/association/besoin_detail.html", {
        "besoin": besoin,
        "reservations": besoin.reservations.select_related("don", "don__donateur"),
    })


@role_required("association")
def asso_besoin_modifier(request, pk):
    """Modification d'un besoin actif."""
    besoin = get_object_or_404(services.besoins_visibles(request.user), pk=pk)
    if besoin.statut != Besoin.Statut.ACTIF:
        messages.error(request, _("Seul un besoin actif peut être modifié. Rouvrez-le d'abord."))
        return redirect("asso_besoin_detail", pk=pk)
    form = NeedForm(request.POST or None, initial={c: getattr(besoin, c) for c in CHAMPS_BESOIN})
    if request.method == "POST" and form.is_valid():
        try:
            services.modifier_besoin(pk, request.user, **{c: form.cleaned_data[c] for c in CHAMPS_BESOIN})
        except services.ActionRefusee as exc:
            form.add_error(None, exc.message)
        else:
            messages.success(request, _("Besoin modifié."))
            return redirect("asso_besoin_detail", pk=pk)
    return render(request, "core/association/besoin_form.html", {"form": form, "besoin": besoin})


@role_required("association")
def asso_besoin_dons(request, pk):
    """Trouver un don pour un besoin actif, puis le réserver."""
    besoin = get_object_or_404(services.besoins_visibles(request.user), pk=pk)
    if request.method == "POST":
        try:
            services.reserver_don(int(request.POST.get("don", "")), request.user, besoin=besoin)
        except ValueError:
            messages.error(request, _("Don invalide."))
        except services.Introuvable:
            messages.error(request, _("Ce don n'existe plus."))
        except services.ActionRefusee as exc:
            messages.error(request, exc.message)
        else:
            messages.success(request, _("Don réservé pour ce besoin. Le donateur doit maintenant confirmer."))
            return redirect("asso_besoin_detail", pk=pk)
    peut_reserver = (
        besoin.statut == Besoin.Statut.ACTIF and besoin.quantite_restante > 0
        and besoin.association_id == request.user.id
    )
    return render(request, "core/association/besoin_dons.html", {
        "besoin": besoin, "peut_reserver": peut_reserver,
        "donations": services.dons_pour_besoin(besoin) if peut_reserver else [],
    })


@role_required("association")
def asso_stock(request):
    """Gestion du stock de l'association et historique des mouvements (BF5)."""
    form = StockForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        if request.user.is_admin:
            messages.error(request, _("Un article de stock doit être créé depuis un compte association."))
        else:
            data = form.cleaned_data
            try:
                services.creer_stock(
                    request.user,
                    nom=data["nom"],
                    categorie=data["categorie"],
                    quantite_actuelle=data["quantite_actuelle"],
                    stock_min=data["stock_min"],
                    stock_max=data["stock_max"],
                )
            except services.ActionRefusee as exc:
                form.add_error(None, exc.message)
            else:
                messages.success(request, _("Article ajouté au stock."))
                return redirect("asso_stock")

    items = list(_scope(Stock.objects.select_related("categorie"), request.user))
    for s in items:
        s.pourcent = min(100, round(100 * s.quantite_actuelle / s.stock_max)) if s.stock_max else 0
    mouvements = _scope(
        MouvementStock.objects.select_related("stock", "don", "auteur"),
        request.user,
        field="stock__association",
    )[:15]
    return render(request, "core/association/stock.html", {
        "items": items,
        "form": form,
        "mouvements": mouvements,
        "mouvement_types": MouvementStock.Type.choices,
    })


@role_required("association")
@require_POST
def asso_stock_mouvement(request, pk):
    """Enregistre une entrée, sortie ou ajustement sur un article de stock."""
    type_mvt = request.POST.get("type", "")
    try:
        quantite = int(request.POST.get("quantite", ""))
        services.enregistrer_mouvement_stock(pk, type_mvt, quantite, request.user)
    except ValueError:
        messages.error(request, _("Quantité invalide."))
    except (services.Introuvable, services.ActionRefusee) as exc:
        messages.error(request, getattr(exc, "message", _("Article introuvable.")))
    else:
        messages.success(request, _("Mouvement de stock enregistré."))
    return redirect("asso_stock")


@role_required("association")
@require_POST
def asso_stock_seuils(request, pk):
    """Met à jour les seuils minimum et maximum d'un article de stock."""
    try:
        stock_min = int(request.POST.get("stock_min", ""))
        stock_max = int(request.POST.get("stock_max", ""))
        services.modifier_seuils_stock(pk, request.user, stock_min=stock_min, stock_max=stock_max)
    except ValueError:
        messages.error(request, _("Seuils invalides."))
    except (services.Introuvable, services.ActionRefusee) as exc:
        messages.error(request, getattr(exc, "message", _("Article introuvable.")))
    else:
        messages.success(request, _("Seuils de stock mis à jour."))
    return redirect("asso_stock")


@role_required("association")
def asso_distribution(request):
    """Tableau de distribution des dons réservés par l'association."""
    reservations = _scope(
        Reservation.objects.filter(statut__in=Reservation.ACTIVES), request.user,
    )
    confirmed = set(reservations.filter(statut="CONFIRMEE").values_list("don_id", flat=True))
    donations = list(
        Don.objects.filter(pk__in=reservations.values("don_id"))
        .select_related("categorie")
    )
    _avec_distance(donations, request.user)
    for d in donations:
        d.reservation_confirmee = d.pk in confirmed
    board = [
        (_("Réservés"), "RESERVE"), (_("Collectés"), "COLLECTE"),
        (_("Reçus"), "RECU"), (_("Distribués"), "DISTRIBUE"),
    ]
    columns = [
        {"title": title, "code": code, "items": [d for d in donations if d.statut == code]}
        for title, code in board
    ]
    return render(request, "core/association/distribution.html", {"columns": columns})
