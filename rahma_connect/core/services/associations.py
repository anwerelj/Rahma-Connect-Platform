"""Besoins et stock des associations (BF4, BF5)."""

from ..models import Besoin, Utilisateur
from .donations import _exiger_role


def creer_besoin(association, *, categorie, description, quantite, priorite, localisation, demande=None):
    _exiger_role(association, Utilisateur.Role.ASSOCIATION)
    return Besoin.objects.create(
        association=association, categorie=categorie, description=description,
        quantite=quantite, priorite=priorite, localisation=localisation, demande=demande,
    )
