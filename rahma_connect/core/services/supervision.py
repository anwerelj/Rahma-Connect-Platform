"""Supervision par l'administrateur (BF8) : toutes les livraisons et tous les stocks, en lecture seule."""

from datetime import timedelta

from django.db.models import BooleanField, Case, F, Max, OuterRef, Q, Subquery, Value, When
from django.db.models.functions import Coalesce
from django.utils import timezone

from ..models import HistoriqueStatut, Mission, Stock
from ._commun import _exiger_role
from .parametres import lire_parametres

M = Mission.Statut


def livraisons_supervisees(admin):
    """
    Toutes les missions, les plus récentes d'abord. Chacune reçoit `dernier_changement`
    (date du dernier changement de statut) et `a_relancer` : non livrée et sans changement
    depuis le délai de relance (page « Paramètres », 48 h par défaut).
    """
    _exiger_role(admin)
    limite = timezone.now() - timedelta(hours=lire_parametres().delai_relance_heures)
    dernier = (
        HistoriqueStatut.objects.filter(objet_type=HistoriqueStatut.Objet.MISSION, objet_id=OuterRef("pk"))
        .order_by("-date").values("date")[:1]
    )
    return (
        Mission.objects.select_related("don", "association", "livreur")
        .annotate(dernier_changement=Coalesce(Subquery(dernier), F("date_creation")))
        .annotate(a_relancer=Case(
            When(~Q(statut=M.LIVRE) & Q(dernier_changement__lt=limite), then=Value(True)),
            default=Value(False), output_field=BooleanField(),
        ))
    )


# Filtres de la page « Livraisons »
ETATS_LIVRAISON = {
    "sans_livreur": Q(livreur__isnull=True) & ~Q(statut=M.LIVRE),
    "en_cours": Q(livreur__isnull=False) & ~Q(statut=M.LIVRE),
    "a_relancer": Q(a_relancer=True),
    "livrees": Q(statut=M.LIVRE),
}


def stocks_supervises(admin):
    """
    Articles de toutes les associations, stocks faibles d'abord.
    Chacun reçoit `faible` et `dernier_mouvement` (None s'il n'a jamais bougé).
    """
    _exiger_role(admin)
    return (
        Stock.objects.select_related("categorie", "association")
        .annotate(
            faible=Case(When(quantite_actuelle__lt=F("stock_min"), then=Value(True)),
                        default=Value(False), output_field=BooleanField()),
            dernier_mouvement=Max("mouvements__date"),
        )
        .order_by("-faible", "association__nom", "nom")
    )
