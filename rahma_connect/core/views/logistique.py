"""
Vues pour le rôle PARTENAIRE LOGISTIQUE.
Gestion des missions de livraison.
"""

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _

from ..decorators import role_required
from ..models import Mission
from ..services import ETAPE_SUIVANTE, carte_missions, missions_visibles


@role_required("logistique")
def missions(request):
    """Liste des missions (3 onglets : dispo, mes missions, terminées)."""
    qs = Mission.objects.select_related("don", "livreur", "association")
    tab = request.GET.get("onglet", "dispo")
    if tab == "mes":
        shown = qs.filter(livreur=request.user).exclude(statut=Mission.Statut.LIVRE)
    elif tab == "terminees":
        shown = qs.filter(livreur=request.user, statut=Mission.Statut.LIVRE)
    else:
        tab = "dispo"
        shown = qs.filter(livreur__isnull=True)
    return render(request, "core/logistique/missions.html", {
        "missions": shown, "tab": tab, "carte": carte_missions(shown, request.user),
    })


@role_required("logistique")
def mission_detail(request, pk):
    """Page de détail d'une mission avec bouton d'action."""
    mission = missions_visibles(request.user).filter(pk=pk).first()
    if mission is None:
        # Souvent un livreur qui ouvre la notification d'une mission déjà prise : l'expliquer.
        get_object_or_404(Mission, pk=pk)
        messages.error(request, _("Cette mission est assignée à un autre livreur."))
        return redirect("missions")
    return render(request, "core/logistique/mission_detail.html", {
        "m": mission, "next_step": ETAPE_SUIVANTE.get(mission.statut),
        "carte": carte_missions([mission], request.user),
    })
