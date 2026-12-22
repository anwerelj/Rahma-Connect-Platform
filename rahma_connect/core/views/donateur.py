"""
Vues pour le rôle DONATEUR.
Gestion des dons et des réservations.
"""

from django.contrib import messages
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _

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
        try:
            services.publier_don(
                request.user,
                titre=data["titre"],
                categorie=data["categorie"],
                description=data["description"],
                quantite=data["quantite"],
                etat=data["etat"],
                localisation=data["localisation"],
                date_limite=data["date_limite"],
                photo=data.get("photo"),
                **form.coordonnees(),
            )
        except services.ActionRefusee as exc:
            form.add_error(None, exc.message)
        else:
            messages.success(request, _("Votre don a été publié. Merci pour votre générosité !"))
            return redirect("mes_dons")
    return render(request, "core/donateur/don_form.html", {"form": form})


@role_required("donateur")
def don_modifier(request, pk):
    """Modification d'un don encore disponible (par son donateur)."""
    don = get_object_or_404(services.dons_visibles(request.user), pk=pk)
    if don.statut != Don.Statut.DISPONIBLE:
        messages.error(request, _("Un don réservé, collecté ou annulé ne peut plus être modifié."))
        return redirect("don_detail", pk=don.pk)
    initial = {champ: getattr(don, champ) for champ in
               ("titre", "categorie", "description", "quantite", "etat", "localisation", "date_limite",
                "latitude", "longitude")}
    form = DonationForm(request.POST or None, request.FILES or None, initial=initial, edition=True)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            services.modifier_don(
                don.pk, request.user,
                titre=data["titre"], categorie=data["categorie"], description=data["description"],
                quantite=data["quantite"], etat=data["etat"], localisation=data["localisation"],
                date_limite=data["date_limite"],
                photo=data.get("photo"), supprimer_photo=data.get("supprimer_photo", False),
                **form.coordonnees(),
            )
        except services.ActionRefusee as exc:
            form.add_error(None, exc.message)
        else:
            messages.success(request, _("Votre don a été modifié."))
            return redirect("don_detail", pk=don.pk)
    return render(request, "core/donateur/don_form.html", {"form": form, "don": don})


@role_required("donateur")
def reservations(request):
    """Liste des réservations faites sur mes dons."""
    items = Reservation.objects.filter(don__donateur=request.user).select_related("don", "association")
    return render(request, "core/donateur/reservations.html", {"items": items})


@role_required("donateur", "association", "logistique")
def donation_detail(request, pk):
    """Page de détail d'un don."""
    # Un donateur ne voit que ses propres dons (404 sinon, pour ne rien révéler).
    don = get_object_or_404(services.dons_visibles(request.user).select_related("categorie", "donateur"), pk=pk)
    _avec_distance([don], request.user)
    return render(request, "core/donateur/don_detail.html", {
        "don": don, "history": services.historique(don),
    })


@role_required("donateur", "association", "logistique")
def don_qr(request, pk):
    """Génère le QR code SVG unique du don (BF11)."""
    don = get_object_or_404(services.dons_visibles(request.user), pk=pk)
    detail_url = request.build_absolute_uri(reverse("don_detail", args=[don.pk]))
    svg_bytes = services.qr_code_don_svg(don, detail_url)
    response = HttpResponse(svg_bytes, content_type="image/svg+xml")
    if request.GET.get("download"):
        response["Content-Disposition"] = f'attachment; filename="{don.ref}.svg"'
    return response
