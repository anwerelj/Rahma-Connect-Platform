"""
Vues pour le rôle BÉNÉFICIAIRE.
Gestion des demandes d'aide.
"""

from django.contrib import messages
from django.http import Http404
from django.shortcuts import redirect, render

from .. import services
from ..decorators import role_required
from ..forms import HelpRequestForm
from ..models import DemandeAide


@role_required("beneficiaire")
def mes_demandes(request):
    """Liste des demandes d'aide du bénéficiaire."""
    mine = DemandeAide.objects.filter(beneficiaire=request.user).select_related("categorie", "beneficiaire")
    return render(request, "core/beneficiaire/mes_demandes.html", {"requests": mine})


@role_required("beneficiaire")
def demande_nouvelle(request):
    """Formulaire pour soumettre une nouvelle demande d'aide."""
    form = HelpRequestForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        services.soumettre_demande(
            request.user,
            categorie=data["categorie"],
            titre=data["titre"],
            description=data["description"],
            quantite=data["quantite"],
            motif=data["motif"],
            priorite=data["priorite"],
            localisation=data["localisation"],
        )
        messages.success(request, "Votre demande a été envoyée. Une association va l'examiner.")
        return redirect("mes_demandes")
    return render(request, "core/beneficiaire/demande_form.html", {"form": form})


@role_required("beneficiaire", "association")
def demande_detail(request, pk):
    """Page de détail d'une demande d'aide."""
    try:
        req = DemandeAide.objects.select_related("categorie", "beneficiaire").get(pk=pk)
    except DemandeAide.DoesNotExist:
        raise Http404("Demande introuvable")
    return render(request, "core/beneficiaire/demande_detail.html", {"req": req})
