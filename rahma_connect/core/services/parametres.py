"""Paramètres de la plateforme réglés par l'administrateur (BF8)."""

from django.utils.translation import gettext as _

from ..models import Parametres
from ._commun import _exiger_role
from .errors import ActionRefusee

CRITERES = ("compatibilite", "urgence", "distance", "quantite", "historique")
DELAI_RELANCE_MAX = 720  # 30 jours

CHAMPS_PARAMETRES = tuple(f"poids_{c}" for c in CRITERES) + ("delai_relance_heures",)
VALEURS_PAR_DEFAUT = {champ: Parametres._meta.get_field(champ).default for champ in CHAMPS_PARAMETRES}


def lire_parametres():
    """Paramètres enregistrés, ou les valeurs par défaut si rien n'a encore été modifié."""
    return Parametres.objects.select_related("modifie_par").filter(pk=1).first() or Parametres(pk=1)


def poids_du_score():
    """{critère: poids} du score de matching ; la somme vaut 100."""
    parametres = lire_parametres()
    return {c: getattr(parametres, f"poids_{c}") for c in CRITERES}


def modifier_parametres(acteur, **valeurs):
    """Enregistre tous les paramètres. Les poids doivent faire 100 au total."""
    _exiger_role(acteur)
    if set(valeurs) != set(CHAMPS_PARAMETRES):
        raise ActionRefusee()
    poids = [valeurs[f"poids_{c}"] for c in CRITERES]
    if min(poids) < 0 or sum(poids) != 100:
        raise ActionRefusee(_("La somme des poids doit faire 100 (actuellement %(total)s).") % {"total": sum(poids)})
    if not 1 <= valeurs["delai_relance_heures"] <= DELAI_RELANCE_MAX:
        raise ActionRefusee(_("Le délai doit être compris entre 1 et %(max)s heures.") % {"max": DELAI_RELANCE_MAX})
    parametres, _cree = Parametres.objects.update_or_create(pk=1, defaults={**valeurs, "modifie_par": acteur})
    return parametres


def reinitialiser_parametres(acteur):
    """Remet les valeurs par défaut."""
    return modifier_parametres(acteur, **VALEURS_PAR_DEFAUT)
