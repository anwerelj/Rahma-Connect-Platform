"""Données des cartes (BF9) : points et trajets affichés par static/core/js/carte.js."""

from django.urls import reverse
from django.utils.translation import gettext as _

# 3 décimales ≈ 100 m : dans les listes, l'adresse exacte d'un donateur n'est pas montrée.
DECIMALES_LISTE = 3


def _position(objet, decimales=6):
    """[latitude, longitude], ou None si la position est inconnue."""
    if objet is None or objet.latitude is None or objet.longitude is None:
        return None
    return [round(float(objet.latitude), decimales), round(float(objet.longitude), decimales)]


class _Carte:
    def __init__(self, user):
        self.points, self.trajets, self.sans_position = {}, [], 0
        self.moi = _position(user)

    def ajouter(self, genre, position, titre, detail, lien=""):
        """Les éléments de même type au même endroit partagent un seul repère."""
        point = self.points.setdefault((genre, *position), {"type": genre, "position": position, "items": []})
        point["items"].append({"titre": titre, "detail": detail, "lien": lien})

    def donnees(self):
        """None s'il n'y a rien à montrer (la page n'affiche alors pas de carte)."""
        if not self.points:
            return None
        if self.moi:
            self.ajouter("moi", self.moi, _("Votre position"), "")
        return {"points": list(self.points.values()), "trajets": self.trajets, "sans_position": self.sans_position}


def carte_dons(dons, user):
    """Carte des dons ; chaque don peut porter `distance_km` (voir _avec_distance)."""
    carte = _Carte(user)
    for don in dons:
        position = _position(don, DECIMALES_LISTE)
        if position is None:
            carte.sans_position += 1
            continue
        detail = don.localisation
        if getattr(don, "distance_km", None) is not None:
            detail += " · " + _("%(km)s km") % {"km": don.distance_km}
        carte.ajouter("don", position, don.titre, detail, reverse("don_detail", args=[don.pk]))
    return carte.donnees()


def carte_missions(missions, user):
    """Collecte, livraison et trajet (à vol d'oiseau) de chaque mission.

    Le lieu de collecte n'est exact que pour les missions du livreur connecté. Celles d'un
    autre livreur ne sont jamais placées sur la carte.
    """
    carte = _Carte(user)
    for mission in missions:
        if not user.is_admin and mission.livreur_id not in (None, user.pk):
            continue
        exact = user.is_admin or mission.livreur_id == user.pk
        collecte = _position(mission.don, 6 if exact else DECIMALES_LISTE)
        livraison = _position(mission.association)
        titre = f"{_('Mission #%(numero)s') % {'numero': mission.pk}} · {mission.don.titre}"
        lien = reverse("mission_detail", args=[mission.pk])
        if collecte:
            carte.ajouter("collecte", collecte, titre, mission.point_collecte, lien)
        if livraison:
            carte.ajouter("livraison", livraison, titre, mission.point_livraison, lien)
        if collecte and livraison:
            carte.trajets.append([collecte, livraison])
        else:
            carte.sans_position += 1
    return carte.donnees()
