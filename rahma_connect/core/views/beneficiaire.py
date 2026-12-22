"""
Vues pour le rôle BÉNÉFICIAIRE (et détail partagé avec les associations).
Gestion des demandes d'aide (BF3).
"""

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _

from .. import data as db
from .. import services
from ..decorators import role_required
from ..forms import HelpRequestForm
from ..models import DemandeAide, Reservation

CHAMPS_FORMULAIRE = ("categorie", "titre", "description", "quantite", "motif", "priorite", "localisation")


@role_required("beneficiaire")
def mes_demandes(request):
    """Liste des demandes d'aide du bénéficiaire, filtrable par statut."""
    mine = DemandeAide.objects.filter(beneficiaire=request.user).select_related("categorie", "beneficiaire")
    status = request.GET.get("statut", "")
    if status in db.REQUEST_STATUS:
        mine = mine.filter(statut=status)
    statuses = {k: v for k, v in db.REQUEST_STATUS.items() if k != "CREE"}
    return render(request, "core/beneficiaire/mes_demandes.html", {
        "requests": mine, "status_filter": status, "statuses": statuses,
    })


@role_required("beneficiaire")
def demande_nouvelle(request):
    """Formulaire pour soumettre une nouvelle demande d'aide."""
    form = HelpRequestForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        services.soumettre_demande(request.user, **{c: form.cleaned_data[c] for c in CHAMPS_FORMULAIRE},
                                   **form.coordonnees())
        messages.success(request, _("Votre demande a été envoyée. Une association va l'examiner."))
        return redirect("mes_demandes")
    return render(request, "core/beneficiaire/demande_form.html", {"form": form})


@role_required("beneficiaire")
def demande_modifier(request, pk):
    """Modification d'une demande encore en attente de validation."""
    demande = get_object_or_404(services.demandes_visibles(request.user), pk=pk)
    if demande.statut != DemandeAide.Statut.EN_ATTENTE:
        messages.error(request, _("Une demande déjà examinée ne peut plus être modifiée."))
        return redirect("demande_detail", pk=demande.pk)
    form = HelpRequestForm(request.POST or None, initial={c: getattr(demande, c) for c in CHAMPS_FORMULAIRE + ("latitude", "longitude")})
    if request.method == "POST" and form.is_valid():
        try:
            services.modifier_demande(demande.pk, request.user, **{c: form.cleaned_data[c] for c in CHAMPS_FORMULAIRE},
                                      **form.coordonnees())
        except services.ActionRefusee as exc:
            form.add_error(None, exc.message)
        else:
            messages.success(request, _("Votre demande a été modifiée."))
            return redirect("demande_detail", pk=demande.pk)
    return render(request, "core/beneficiaire/demande_form.html", {"form": form, "demande": demande})


@role_required("beneficiaire", "association")
def demande_detail(request, pk):
    """Détail d'une demande : le bénéficiaire ne voit que les siennes,
    une association vérifiée voit les demandes en attente et celles qu'elle suit."""
    req = get_object_or_404(
        services.demandes_visibles(request.user).select_related("categorie", "beneficiaire", "association"), pk=pk,
    )
    reservation = (
        Reservation.objects.filter(demande=req, statut__in=Reservation.ACTIVES)
        .select_related("don", "don__categorie").first()
    )
    return render(request, "core/beneficiaire/demande_detail.html", {
        "req": req, "history": services.historique(req), "reservation": reservation,
    })
