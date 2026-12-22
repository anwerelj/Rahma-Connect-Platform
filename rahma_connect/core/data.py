"""
data.py — Constantes d'affichage partagées par les vues et les templates.

(Les anciens convertisseurs « objet → dictionnaire » ont été supprimés :
les templates reçoivent maintenant directement les objets du modèle.)
"""

from django.utils.functional import lazy
from django.utils.translation import gettext, gettext_lazy as _

from .models import Categorie, Utilisateur

ROLES = dict(Utilisateur.Role.choices)


# Catégories créées par « seed » : leur nom est en base, en français. Il est traduit à
# l'affichage (filtre `traduit`) ; une catégorie ajoutée par l'administrateur reste telle quelle.
CATEGORIES_TRADUITES = [
    _("Alimentation"), _("Vêtements"), _("Éducation"), _("Informatique"), _("Maison"),
    _("Repas, produits alimentaires, produits emballés"), _("Vêtements, chaussures, couvertures"),
    _("Livres, cahiers, stylos, sacs, fournitures"), _("Ordinateurs, écrans, claviers, imprimantes"),
    _("Meubles, équipements, literie"),
]
SUFFIXE_DONS_RECUS = " (dons reçus)"  # article de stock créé par les services pour les dons reçus


def traduire_nom(texte):
    """Texte de la base dans la langue active s'il est connu, sinon tel quel."""
    if not texte:
        return texte
    if texte.endswith(SUFFIXE_DONS_RECUS):
        return gettext("%(categorie)s (dons reçus)") % {"categorie": gettext(texte.removesuffix(SUFFIXE_DONS_RECUS))}
    return gettext(texte)


traduire_nom_lazy = lazy(traduire_nom, str)  # pour `notifier` : traduit dans la langue du destinataire


def categories_actives():
    """Catégories proposées dans les formulaires et les filtres."""
    return Categorie.objects.filter(active=True).order_by("nom")


# Statuts et leurs affichages (label, couleur)
DONATION_STATUS = {
    "DISPONIBLE": (_("Disponible"), "green"),
    "RESERVE": (_("Réservé"), "amber"),
    "COLLECTE": (_("Collecté"), "blue"),
    "RECU": (_("Reçu"), "blue"),
    "DISTRIBUE": (_("Distribué"), "purple"),
    "ANNULE": (_("Annulé"), "red"),
}

REQUEST_STATUS = {
    "CREE": (_("Créée"), "gray"),
    "EN_ATTENTE": (_("En attente de validation"), "amber"),
    "VALIDE": (_("Validée par l'association"), "green"),
    "REFUSE": (_("Refusée"), "red"),
    "DON_TROUVE": (_("Don trouvé"), "blue"),
    "EN_LIVRAISON": (_("Livraison en cours"), "blue"),
    "RECU": (_("Reçue"), "purple"),
    "ANNULEE": (_("Annulée"), "gray"),
}

DELIVERY_STATUS = {
    "CREE": (_("Créée"), "gray"),
    "ACCEPTE": (_("Acceptée"), "amber"),
    "EN_ROUTE": (_("En route"), "blue"),
    "RECUPERE": (_("Don récupéré"), "blue"),
    "EN_LIVRAISON": (_("En livraison"), "blue"),
    "LIVRE": (_("Livré"), "purple"),
}

PRIORITY = {
    "FAIBLE": (_("Faible"), "gray"),
    "MOYENNE": (_("Moyenne"), "blue"),
    "ELEVEE": (_("Élevée"), "amber"),
    "URGENTE": (_("Urgente"), "red"),
}

NEED_STATUS = {
    "ACTIF": (_("Actif"), "green"),
    "SATISFAIT": (_("Satisfait"), "purple"),
    "ANNULE": (_("Annulé"), "gray"),
}

REPORT_STATUS = {
    "OUVERT": (_("Ouvert"), "red"),
    "EN_COURS": (_("En cours"), "amber"),
    "TRAITE": (_("Traité"), "green"),
}

# Table de correspondance pour les badges dans les templates
STATUS_TABLES = {
    "donation": DONATION_STATUS,
    "request": REQUEST_STATUS,
    "delivery": DELIVERY_STATUS,
    "priority": PRIORITY,
    "need": NEED_STATUS,
    "report": REPORT_STATUS,
}

# Étapes de progression pour chaque type
STEPS = {
    "donation": ["DISPONIBLE", "RESERVE", "COLLECTE", "RECU", "DISTRIBUE"],
    "request": ["CREE", "EN_ATTENTE", "VALIDE", "DON_TROUVE", "EN_LIVRAISON", "RECU"],
    "delivery": ["CREE", "ACCEPTE", "EN_ROUTE", "RECUPERE", "EN_LIVRAISON", "LIVRE"],
}
