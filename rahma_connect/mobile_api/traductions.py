"""Correspondance entre les codes de l'application mobile (anglais) et ceux de la base (français)."""

ROLES = {
    "donateur": "donor", "association": "association", "beneficiaire": "beneficiary",
    "logistique": "logistic", "admin": "admin",
}
URGENCE = {"FAIBLE": 1, "MOYENNE": 2, "ELEVEE": 3, "URGENTE": 4}

STATUT_DON = {
    "DISPONIBLE": "AVAILABLE", "RESERVE": "RESERVED", "COLLECTE": "COLLECTED",
    "RECU": "RECEIVED", "DISTRIBUE": "DISTRIBUTED", "ANNULE": "CANCELLED",
}
STATUT_DEMANDE = {
    "CREE": "CREATED", "EN_ATTENTE": "PENDING", "VALIDE": "VALIDATED", "REFUSE": "REJECTED",
    "DON_TROUVE": "DONATION_FOUND", "EN_LIVRAISON": "IN_DELIVERY", "RECU": "RECEIVED", "ANNULEE": "CANCELLED",
}
STATUT_BESOIN = {"ACTIF": "OPEN", "SATISFAIT": "FULFILLED", "ANNULE": "CLOSED"}
STATUT_RESERVATION = {
    "EN_ATTENTE": "PENDING_DONOR", "CONFIRMEE": "CONFIRMED", "REFUSEE": "REFUSED", "ANNULEE": "CANCELLED",
}
STATUT_MISSION = {
    "CREE": "CREATED", "ACCEPTE": "ACCEPTED", "EN_ROUTE": "EN_ROUTE", "RECUPERE": "PICKED_UP",
    "EN_LIVRAISON": "IN_DELIVERY", "LIVRE": "DELIVERED",
}
STATUT_SIGNALEMENT = {"OUVERT": "OPEN", "EN_COURS": "OPEN", "TRAITE": "RESOLVED"}

# Type d'objet de l'historique : nom mobile et statuts correspondants.
OBJETS = {
    "don": ("donation", STATUT_DON), "demande": ("request", STATUT_DEMANDE),
    "reservation": ("reservation", STATUT_RESERVATION), "mission": ("delivery", STATUT_MISSION),
}
CRITERES = {
    "compatibilite": "compatibility", "urgence": "urgency", "distance": "distance",
    "quantite": "quantity", "historique": "history",
}


def vers_base(table, code):
    """Code(s) de la base pour un code mobile ; liste vide si le code est inconnu."""
    return [fr for fr, en in table.items() if en == code]
