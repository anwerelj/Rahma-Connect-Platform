"""
data.py — Constantes d'affichage partagées par les vues et les templates.

(Les anciens convertisseurs « objet → dictionnaire » ont été supprimés :
les templates reçoivent maintenant directement les objets du modèle.)
"""

from .models import Categorie, Utilisateur

ROLES = dict(Utilisateur.Role.choices)


def categories_actives():
    """Catégories proposées dans les formulaires et les filtres."""
    return Categorie.objects.filter(active=True).order_by("nom")


# Statuts et leurs affichages (label, couleur)
DONATION_STATUS = {
    "DISPONIBLE": ("Disponible", "green"),
    "RESERVE": ("Réservé", "amber"),
    "COLLECTE": ("Collecté", "blue"),
    "RECU": ("Reçu", "blue"),
    "DISTRIBUE": ("Distribué", "purple"),
    "ANNULE": ("Annulé", "red"),
}

REQUEST_STATUS = {
    "CREE": ("Créée", "gray"),
    "EN_ATTENTE": ("En attente de validation", "amber"),
    "VALIDE": ("Validée par l'association", "green"),
    "REFUSE": ("Refusée", "red"),
    "DON_TROUVE": ("Don trouvé", "blue"),
    "EN_LIVRAISON": ("Livraison en cours", "blue"),
    "RECU": ("Reçue", "purple"),
    "ANNULEE": ("Annulée", "gray"),
}

DELIVERY_STATUS = {
    "CREE": ("Créée", "gray"),
    "ACCEPTE": ("Acceptée", "amber"),
    "EN_ROUTE": ("En route", "blue"),
    "RECUPERE": ("Don récupéré", "blue"),
    "EN_LIVRAISON": ("En livraison", "blue"),
    "LIVRE": ("Livré", "purple"),
}

PRIORITY = {
    "FAIBLE": ("Faible", "gray"),
    "MOYENNE": ("Moyenne", "blue"),
    "ELEVEE": ("Élevée", "amber"),
    "URGENTE": ("Urgente", "red"),
}

NEED_STATUS = {
    "ACTIF": ("Actif", "green"),
    "SATISFAIT": ("Satisfait", "purple"),
    "ANNULE": ("Annulé", "gray"),
}

REPORT_STATUS = {
    "OUVERT": ("Ouvert", "red"),
    "EN_COURS": ("En cours", "amber"),
    "TRAITE": ("Traité", "green"),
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
