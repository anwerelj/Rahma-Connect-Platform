"""
Vues pour le rôle ASSOCIATION.
Gestion des demandes, besoins, dons disponibles, stock et distribution.
"""

from django.contrib import messages
from django.db.models import Q
from django.shortcuts import redirect, render

from .. import data as db
from .. import services
from ..decorators import role_required
from ..forms import NeedForm
from ..models import Besoin, DemandeAide, Don, Reservation, Stock
from .common import _avec_distance


def _scope(qs, user, field="association"):
    """L'administrateur voit tout ; une association ne voit que ses données."""
    return qs if user.is_admin else qs.filter(**{field: user})


@role_required("association")
def donations_list(request):
    """Liste des dons disponibles à réserver."""
    donations = Don.objects.filter(statut=Don.Statut.DISPONIBLE).select_related("categorie", "donateur")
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
    })


@role_required("association")
def asso_demandes(request):
    """Tableau de gestion des demandes d'aide."""
    reqs = DemandeAide.objects.select_related("categorie", "beneficiaire")
    return render(request, "core/association/demandes.html", {
        "pending": reqs.filter(statut="EN_ATTENTE"),
        "validated": reqs.filter(statut__in=("VALIDE", "DON_TROUVE", "EN_LIVRAISON")),
        "closed": reqs.filter(statut__in=("REFUSE", "RECU")),
    })


@role_required("association")
def asso_besoins(request):
    """Liste des besoins déclarés par l'association."""
    needs = _scope(Besoin.objects.select_related("categorie"), request.user)
    return render(request, "core/association/besoins.html", {"needs": needs})


@role_required("association")
def asso_besoin_nouveau(request):
    """Formulaire pour déclarer un nouveau besoin."""
    form = NeedForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        if request.user.is_admin:
            messages.error(request, "Un besoin doit être déclaré depuis un compte association.")
        else:
            data = form.cleaned_data
            services.creer_besoin(
                request.user,
                categorie=data["categorie"],
                description=data["description"],
                quantite=data["quantite"],
                priorite=data["priorite"],
                localisation=data["localisation"],
            )
            messages.success(request, "Besoin enregistré.")
            return redirect("asso_besoins")
    return render(request, "core/association/besoin_form.html", {"form": form})


@role_required("association")
def asso_stock(request):
    """Gestion du stock de l'association."""
    items = list(_scope(Stock.objects.select_related("categorie"), request.user))
    for s in items:
        s.pourcent = min(100, round(100 * s.quantite_actuelle / s.stock_max)) if s.stock_max else 0
    return render(request, "core/association/stock.html", {"items": items})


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
        ("Réservés", "RESERVE"), ("Collectés", "COLLECTE"),
        ("Reçus", "RECU"), ("Distribués", "DISTRIBUE"),
    ]
    columns = [
        {"title": title, "code": code, "items": [d for d in donations if d.statut == code]}
        for title, code in board
    ]
    return render(request, "core/association/distribution.html", {"columns": columns})
