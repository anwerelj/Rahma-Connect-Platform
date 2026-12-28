"""
Matching par score (cahier des charges §8.2) : note sur 100 d'un don pour une demande d'aide
ou pour un besoin d'association (mêmes critères ; `demande` désigne l'un ou l'autre).

C'est une formule pondérée, pas du Machine Learning. Chaque critère reçoit une note
entre 0 et 1, multipliée par son poids. Les points affichés sont des entiers et le
score est exactement leur somme : l'association peut vérifier chaque recommandation.
Les poids se règlent dans la page « Paramètres » de l'administrateur (services/parametres.py).
Le score ne décide de rien : c'est toujours l'association qui réserve.

L'urgence et l'ancienneté viennent de la demande : elles sont identiques pour tous les
dons proposés à une même demande. L'ordre des dons dépend donc de la compatibilité,
de la distance, de la quantité et de la date limite.
"""

from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from ..models import Priorite
from .geo import _normaliser, distance_entre
from .parametres import poids_du_score

LABELS = {
    "compatibilite": gettext_lazy("Compatibilité"),
    "urgence": gettext_lazy("Urgence"),
    "distance": gettext_lazy("Distance"),
    "quantite": gettext_lazy("Quantité"),
    "historique": gettext_lazy("Ancienneté / date limite"),
}

NOTE_URGENCE = {
    Priorite.FAIBLE: 0.25,
    Priorite.MOYENNE: 0.5,
    Priorite.ELEVEE: 0.75,
    Priorite.URGENTE: 1,
}

DISTANCE_MAX_KM = 100    # au-delà : 0 point
ANCIENNETE_MAX_JOURS = 30  # demande en attente depuis 30 jours ou plus : note maximale
DATE_LIMITE_JOURS = 30   # date limite dans moins de 30 jours : la note monte (anti-gaspillage, §8.4)


def _singulier(mot):
    return mot[:-1] if len(mot) > 3 and mot[-1] in "sx" else mot


# Mots trop généraux pour dire que deux articles se ressemblent.
_MOTS_VIDES = {_singulier(mot) for mot in (
    "les des une pour mes mon ma ses son nos notre votre vos leur leurs avec sans dans sur par "
    "aux est sont qui que pas plus tres bon etat neuf lot don dons aide besoin besoins demande "
    "urgent urgente recherche cherche famille personne".split()
)}


def _mots(texte):
    """Mots utiles d'un texte : sans accents, sans pluriel, sans mots vides."""
    return {_singulier(m) for m in _normaliser(texte).split() if len(m) >= 3} - _MOTS_VIDES


def _compatibilite(demande, don):
    # Le nom de la catégorie est déjà commun à tous les dons proposés : il ne distingue rien.
    texte = getattr(demande, "titre", "") or demande.description  # un besoin n'a pas de titre
    recherches = _mots(texte) - _mots(demande.categorie.nom)
    communs = recherches & _mots(don.titre)
    if communs:
        return 1, _("Même catégorie, produit proche (« %(mots)s »)") % {"mots": ", ".join(sorted(communs))}
    communs = recherches & _mots(don.description)
    if communs:
        return 0.8, _("Même catégorie, description proche (« %(mots)s »)") % {"mots": ", ".join(sorted(communs))}
    return 0.6, _("Même catégorie")


def _urgence(demande):
    return NOTE_URGENCE[demande.priorite], _("Priorité %(niveau)s") % {"niveau": demande.get_priorite_display().lower()}


def _distance(km, repere):
    if km is None:
        return 0, _("Distance inconnue")
    texte = _("moins de 1") if km < 1 else str(km).replace(".", ",")
    return max(0, 1 - km / DISTANCE_MAX_KM), _("À %(km)s km de %(lieu)s") % {"km": texte, "lieu": repere}


def _quantite(voulue, don):
    if don.quantite >= voulue:
        return 1, _("Quantité suffisante (%(offerte)s pour %(voulue)s demandé(s))") % {
            "offerte": don.quantite, "voulue": voulue}
    return don.quantite / voulue, _("Quantité partielle (%(offerte)s sur %(voulue)s)") % {
        "offerte": don.quantite, "voulue": voulue}


def _historique(demande, don):
    """Le plus fort des deux : ancienneté de la demande ou date limite proche du don."""
    aujourd_hui = timezone.localdate()
    attente = max(0, (aujourd_hui - timezone.localdate(demande.date_creation)).days)
    note = min(1, attente / ANCIENNETE_MAX_JOURS)
    explication = _("En attente depuis %(jours)s jour(s)") % {"jours": attente} if attente else _("Déposé aujourd'hui")
    if don.date_limite:
        restants = max(0, (don.date_limite - aujourd_hui).days)
        note_limite = max(0, 1 - restants / DATE_LIMITE_JOURS)
        if note_limite > note:
            return note_limite, _("À utiliser avant le %(date)s (éviter le gaspillage)") % {
                "date": f"{don.date_limite:%d/%m/%Y}"}
    return note, explication


def evaluer_don(demande, don, distance_km, repere=None, quantite=None, poids_criteres=None):
    """
    (score, critères) d'un don de la même catégorie que la demande.

    `quantite` : quantité recherchée (par défaut, celle de la demande).
    `repere` : le lieu depuis lequel la distance est mesurée, pour l'explication
    (par défaut, l'association). `poids_criteres` : {critère: poids}, par défaut les paramètres.
    critères = [{cle, label, poids, points, pct, explication}], dans l'ordre des poids.
    """
    notes = {
        "compatibilite": _compatibilite(demande, don),
        "urgence": _urgence(demande),
        "distance": _distance(distance_km, repere or _("l'association")),
        "quantite": _quantite(demande.quantite if quantite is None else quantite, don),
        "historique": _historique(demande, don),
    }
    criteres = []
    for cle, poids in (poids_criteres or poids_du_score()).items():
        note, explication = notes[cle]
        points = round(poids * note)
        criteres.append({
            "cle": cle, "label": LABELS[cle], "poids": poids, "points": points,
            "pct": round(points * 100 / poids) if poids else 0, "explication": explication,
        })
    return sum(c["points"] for c in criteres), criteres


def classer_dons(dons, demande, origine, repere, quantite=None):
    """
    Liste des dons, du meilleur score au moins bon. Chaque don reçoit `score`, `criteres`
    et `distance_km`, mesurée depuis `origine` (objet avec latitude / longitude).
    """
    dons = list(dons)
    poids = poids_du_score()
    for don in dons:
        don.distance_km = distance_entre(origine, don)
        don.score, don.criteres = evaluer_don(demande, don, don.distance_km, repere, quantite, poids)
    dons.sort(key=lambda d: (-d.score, d.distance_km is None, d.distance_km or 0, -d.pk))
    return dons
