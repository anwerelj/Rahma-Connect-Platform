"""
Prévision des besoins (cahier des charges §8.3) : demandes d'aide attendues le mois prochain.

1. On compte les demandes par mois et par catégorie (demandes annulées exclues).
2. Pour chaque catégorie, une régression linéaire simple (moindres carrés) prolonge la
   tendance des derniers mois COMPLETS. Le mois en cours, incomplet, n'est pas utilisé :
   il ferait croire à une baisse.
3. L'erreur moyenne (MAE, §8.6) est mesurée en rejouant la prévision sur les mois déjà
   connus : écart moyen entre la valeur prévue et la valeur réelle.

La régression vient de la bibliothèque standard de Python (`statistics`) : même calcul que
`LinearRegression` de Scikit-learn pour une seule variable, sans dépendance supplémentaire.

Si l'historique est trop court, un jeu de données de démonstration peut être utilisé
(réglage PREVISIONS_DEMO) ; le résultat porte alors `demo = True` et l'interface l'indique.
"""

from statistics import fmean, linear_regression

from django.conf import settings
from django.db.models import Count, Min, Sum
from django.db.models.functions import TruncMonth
from django.utils import timezone
from django.utils.translation import gettext as _

from ..models import DemandeAide
from .statistiques import MOIS_COURTS, _depuis, _derniers_mois, _graphique

NB_MOIS = 6     # mois complets utilisés au maximum
MIN_MOIS = 3    # en dessous, pas de prévision
HORIZON = 2     # du dernier mois complet au mois prochain (le mois en cours est entre les deux)

# Demandes par mois : NB_MOIS mois complets puis le mois en cours ; et quantité moyenne par demande.
DONNEES_DEMO = {
    "Alimentation": ([18, 21, 23, 27, 30, 34, 25], 3),
    "Vêtements": ([8, 9, 12, 15, 17, 20, 14], 2),
    "Éducation": ([16, 15, 13, 12, 10, 10, 6], 4),
    "Informatique": ([5, 4, 6, 5, 6, 5, 3], 1),
    "Maison": ([6, 7, 6, 8, 8, 9, 6], 1),
}


def _prolonger(valeurs, horizon=HORIZON):
    """Valeur attendue `horizon` mois après la dernière (jamais négative)."""
    pente, origine = linear_regression(range(len(valeurs)), valeurs)
    return max(0.0, origine + pente * (len(valeurs) - 1 + horizon))


def _erreurs(valeurs):
    """Écarts |prévu - réel| en rejouant la prévision sur les mois déjà connus."""
    return [
        abs(_prolonger(valeurs[:fin]) - valeurs[fin - 1 + HORIZON])
        for fin in range(MIN_MOIS, len(valeurs) - HORIZON + 1)
    ]


def _arrondi(x):
    return int(x + 0.5)


def _tendance(prevu, valeurs):
    """Prévision comparée à la moyenne des 3 derniers mois complets."""
    moyenne = fmean(valeurs[-3:])
    if abs(prevu - moyenne) < max(1, moyenne * 0.1):
        return "stable"
    return "hausse" if prevu > moyenne else "baisse"


def _donnees_reelles():
    """
    (mois, {catégorie: (demandes par mois, quantité moyenne)}), mois en cours compris.

    Le mois de la toute première demande est écarté s'il est dans la période : la
    plateforme n'y a tourné qu'une partie du mois.
    """
    demandes = DemandeAide.objects.exclude(statut=DemandeAide.Statut.ANNULEE)
    mois = _derniers_mois(NB_MOIS + 1)
    premiere = demandes.aggregate(d=Min("date_creation"))["d"]
    if premiere is None:
        return [], {}
    premiere = timezone.localtime(premiere)
    mois = [m for m in mois if m > (premiere.year, premiere.month)]
    if not mois:
        return [], {}

    lignes = (
        demandes.filter(date_creation__gte=_depuis(len(mois)), categorie__active=True)
        .annotate(mois=TruncMonth("date_creation"))
        .order_by().values("categorie__nom", "mois")
        .annotate(n=Count("pk"), unites=Sum("quantite"))
    )
    comptes, unites = {}, {}
    for ligne in lignes:
        cle, nom = (ligne["mois"].year, ligne["mois"].month), ligne["categorie__nom"]
        if cle in mois:
            comptes.setdefault(nom, dict.fromkeys(mois, 0))[cle] = ligne["n"]
            unites[nom] = unites.get(nom, 0) + ligne["unites"]
    return mois, {
        nom: (list(par_mois.values()), unites[nom] / sum(par_mois.values()))
        for nom, par_mois in comptes.items()
    }


def _mois_prochain():
    annee, mois = _derniers_mois(1)[0]
    return (annee + 1, 1) if mois == 12 else (annee, mois + 1)


def prevoir_besoins():
    """
    Demandes attendues le mois prochain, par catégorie, sur toute la plateforme
    (chiffres agrégés, aucune donnée personnelle).

    {mois, disponible, demo, nb_mois, erreur_moyenne,
     categories: [{nom, historique, prevu, unites_prevues, tendance, erreur_moyenne}],
     graphique}
    """
    mois, donnees = _donnees_reelles()
    demo = False
    if (len(mois) - 1 < MIN_MOIS or not donnees) and settings.PREVISIONS_DEMO:
        mois, donnees, demo = _derniers_mois(NB_MOIS + 1), DONNEES_DEMO, True

    annee_p, mois_p = _mois_prochain()
    resultat = {
        "mois": f"{MOIS_COURTS[mois_p - 1]} {annee_p}", "disponible": False, "demo": demo,
        "nb_mois": max(0, len(mois) - 1), "erreur_moyenne": None, "categories": [], "graphique": None,
    }
    if len(mois) - 1 < MIN_MOIS or not donnees:
        return resultat

    toutes_erreurs = []
    for nom, (comptes, quantite_moyenne) in donnees.items():
        complets = comptes[:-1]
        brut = _prolonger(complets)
        erreurs = _erreurs(complets)
        toutes_erreurs += erreurs
        resultat["categories"].append({
            "nom": nom, "historique": complets, "prevu": _arrondi(brut),
            "unites_prevues": _arrondi(brut * quantite_moyenne),
            "tendance": _tendance(brut, complets),
            "erreur_moyenne": round(fmean(erreurs), 1) if erreurs else None,
        })
    resultat["categories"].sort(key=lambda c: (-c["prevu"], c["nom"]))

    items = [
        {"label": MOIS_COURTS[m - 1], "value": sum(comptes[i] for comptes, _ in donnees.values())}
        for i, (_, m) in enumerate(mois)
    ]
    items[-1]["label"] = _("%(mois)s (en cours)") % {"mois": items[-1]["label"]}
    items.append({"label": _("%(mois)s (prévu)") % {"mois": MOIS_COURTS[mois_p - 1]}, "prevision": True,
                  "value": sum(c["prevu"] for c in resultat["categories"])})
    resultat.update(
        disponible=True,
        erreur_moyenne=round(fmean(toutes_erreurs), 1) if toutes_erreurs else None,
        graphique=_graphique("previsions", _("Demandes d'aide par mois"), items, type_="colonnes"),
    )
    return resultat
