"""
Custom template tags and filters for Rahma Connect.
"""

import re

from django import template
from django.utils.html import format_html
from django.utils.translation import gettext as _

from .. import data as db

register = template.Library()


@register.filter
def badge(code, kind):
    """Display a colored badge from a status code."""
    label, color = db.STATUS_TABLES[kind].get(code, (code, "gray"))
    return format_html('<span class="badge badge-{}">{}</span>', color, label)


@register.filter
def status_label(code, kind):
    """Return just the status label without HTML."""
    return db.STATUS_TABLES[kind].get(code, (code, "gray"))[0]


@register.filter
def traduit(texte):
    """Traduit un texte de la base s'il est connu (ex. nom de catégorie), sinon le laisse tel quel."""
    return db.traduire_nom(texte)


# Commentaires d'historique écrits par les services : enregistrés en français, traduits ici.
# Les autres (motif d'un refus...) sont écrits par les utilisateurs et restent inchangés.
def _commentaire_fixe(texte):
    return {
        "Demande soumise": _("Demande soumise"),
        "Demande modifiée": _("Demande modifiée"),
        "Annulée par le bénéficiaire": _("Annulée par le bénéficiaire"),
        "Publication du don": _("Publication du don"),
        "Don modifié": _("Don modifié"),
        "Confirmé par QR code": _("Confirmé par QR code"),
        "Confirmé par saisie du code": _("Confirmé par saisie du code"),
        "Réservation refusée par le donateur": _("Réservation refusée par le donateur"),
    }.get(texte)


@register.filter
def commentaire(texte):
    """Commentaire d'historique dans la langue active."""
    if fixe := _commentaire_fixe(texte):
        return fixe
    if m := re.fullmatch(r"Réservation #(\d+)", texte):
        return _("Réservation #%(numero)s") % {"numero": m[1]}
    if m := re.fullmatch(r"Réservation #(\d+) acceptée", texte):
        return _("Réservation #%(numero)s acceptée") % {"numero": m[1]}
    if m := re.fullmatch(r"Mission #(\d+)", texte):
        return _("Mission #%(numero)s") % {"numero": m[1]}
    if m := re.fullmatch(r"Don (RAHMA-DON-[\d-]+) distribué", texte):
        return _("Don %(ref)s distribué") % {"ref": m[1]}
    return texte


@register.inclusion_tag("core/partials/stepper.html")
def stepper(kind, current):
    """Generate the status tracking stepper display."""
    steps = db.STEPS[kind]
    index = steps.index(current) if current in steps else -1
    items = []
    for i, code in enumerate(steps):
        if i < index:
            state = "done"
        elif i == index:
            state = "current"
        else:
            state = "todo"
        items.append({
            "label": db.STATUS_TABLES[kind][code][0],
            "state": state,
            "number": i + 1,
        })
    return {"items": items}


@register.simple_tag
def villes_tn():
    """Noms des villes connues (BF9), proposés dans les champs « ville / localisation »."""
    from ..services.geo import VILLES_TN
    return sorted(VILLES_TN)
