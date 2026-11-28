"""
Vues pour le rôle DONATEUR.
Gestion des dons et des réservations.
"""

from django.contrib import messages
from django.http import Http404
from django.shortcuts import redirect, render

from .. import data as db
from .. import services
from ..decorators import role_required
from ..forms import DonationForm
from ..models import Don, Reservation
from .common import _avec_distance


@role_required("donateur")
def mes_dons(request):
    """Liste des dons publiés par le donateur."""
    mine = Don.objects.filter(donateur=request.user).select_related("categorie")
    status = request.GET.get("statut", "")
    if status in db.DONATION_STATUS:
        mine = mine.filter(statut=status)
    return render(request, "core/donateur/mes_dons.html", {
        "donations": mine, "status_filter": status, "statuses": db.DONATION_STATUS,
    })


@role_required("donateur")
def don_nouveau(request):
    """Formulaire pour publier un nouveau don."""
    form = DonationForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        services.publier_don(
            request.user,
            titre=data["titre"],
            categorie=data["categorie"],
            description=data["description"],
            quantite=data["quantite"],
            etat=data["etat"],
            localisation=data["localisation"],
            date_limite=data["date_limite"],
        )
        messages.success(request, "Votre don a été publié. Merci pour votre générosité !")
        return redirect("mes_dons")
    return render(request, "core/donateur/don_form.html", {"form": form})


@role_required("donateur")
def reservations(request):
    """Liste des réservations faites sur mes dons."""
    items = Reservation.objects.filter(don__donateur=request.user).select_related("don", "association")
    return render(request, "core/donateur/reservations.html", {"items": items})


@role_required("donateur", "association", "logistique")
def donation_detail(request, pk):
    """Page de détail d'un don."""
    try:
        don = Don.objects.select_related("categorie", "donateur").get(pk=pk)
    except Don.DoesNotExist:
        raise Http404("Don introuvable")
    _avec_distance([don], request.user)
    return render(request, "core/donateur/don_detail.html", {
        "don": don, "history": services.historique(don),
    })
