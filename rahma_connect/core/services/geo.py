"""Calculs de distance (BF9) — formule de Haversine, sans PostGIS (§9.4)."""

from math import asin, cos, radians, sin, sqrt

RAYON_TERRE_KM = 6371.0


def haversine_km(lat1, lon1, lat2, lon2):
    """Distance en km entre deux points, ou None si une coordonnée manque."""
    if None in (lat1, lon1, lat2, lon2):
        return None
    lat1, lon1, lat2, lon2 = map(lambda v: radians(float(v)), (lat1, lon1, lat2, lon2))
    a = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lon2 - lon1) / 2) ** 2
    return round(2 * RAYON_TERRE_KM * asin(sqrt(a)), 1)


def distance_entre(a, b):
    """Distance entre deux objets ayant des attributs latitude / longitude."""
    if a is None or b is None:
        return None
    return haversine_km(a.latitude, a.longitude, b.latitude, b.longitude)


# ---------------------------------------------------------------------------
# Coordonnées approximatives des principales villes tunisiennes.
# Sert de solution de repli quand l'utilisateur n'a pas partagé sa position GPS :
# « Sfax » ou « La Marsa, Tunis » suffisent pour calculer une distance.
# ---------------------------------------------------------------------------

VILLES_TN = {
    "Tunis": (36.8065, 10.1815),
    "Ariana": (36.8625, 10.1956),
    "La Marsa": (36.8782, 10.3247),
    "Carthage": (36.8528, 10.3233),
    "Le Bardo": (36.8092, 10.1406),
    "Ben Arous": (36.7531, 10.2189),
    "La Manouba": (36.8101, 10.0956),
    "Bizerte": (37.2744, 9.8739),
    "Nabeul": (36.4561, 10.7376),
    "Hammamet": (36.4000, 10.6167),
    "Zaghouan": (36.4029, 10.1429),
    "Béja": (36.7256, 9.1817),
    "Jendouba": (36.5011, 8.7802),
    "Le Kef": (36.1826, 8.7149),
    "Siliana": (36.0849, 9.3708),
    "Sousse": (35.8256, 10.6360),
    "Monastir": (35.7643, 10.8113),
    "Mahdia": (35.5047, 11.0622),
    "Kairouan": (35.6781, 10.0963),
    "Kasserine": (35.1676, 8.8365),
    "Sidi Bouzid": (35.0382, 9.4849),
    "Sfax": (34.7406, 10.7603),
    "Gafsa": (34.4250, 8.7842),
    "Tozeur": (33.9197, 8.1335),
    "Kébili": (33.7044, 8.9690),
    "Gabès": (33.8815, 10.0982),
    "Médenine": (33.3549, 10.5055),
    "Djerba": (33.8750, 10.8575),
    "Zarzis": (33.5039, 11.1122),
    "Tataouine": (32.9297, 10.4518),
}

# Autres façons courantes d'écrire certaines villes.
_ALIAS = {
    "kef": "Le Kef", "el kef": "Le Kef", "bardo": "Le Bardo", "manouba": "La Manouba",
    "marsa": "La Marsa", "houmt souk": "Djerba", "jerba": "Djerba", "beja": "Béja",
    "gabes": "Gabès", "kebili": "Kébili", "medenine": "Médenine",
}


def _normaliser(texte):
    import unicodedata

    texte = unicodedata.normalize("NFKD", texte or "").encode("ascii", "ignore").decode()
    for sep in "-'’,.;/()":
        texte = texte.replace(sep, " ")
    return " ".join(texte.lower().split())


_NOMS = {_normaliser(nom): nom for nom in VILLES_TN}
_NOMS.update({_normaliser(alias): nom for alias, nom in _ALIAS.items()})
# Les noms les plus longs d'abord : « La Marsa, Tunis » → La Marsa, pas Tunis.
_NOMS_TRIES = sorted(_NOMS, key=len, reverse=True)


def coordonnees_ville(texte):
    """(latitude, longitude) d'une ville connue citée dans `texte`, sinon None."""
    from decimal import Decimal

    cible = f" {_normaliser(texte)} "
    for nom in _NOMS_TRIES:
        if f" {nom} " in cible:
            lat, lon = VILLES_TN[_NOMS[nom]]
            return Decimal(str(lat)), Decimal(str(lon))
    return None


def completer_position(champs, champ_lieu="localisation", objet=None):
    """
    Position des données reçues par l'API, comme dans les formulaires web : le GPS s'il est
    envoyé, sinon la ville citée dans `champ_lieu`. Lieu inconnu, ou inchangé pour un `objet`
    déjà placé : aucune position dans le résultat, pour garder celle enregistrée (souvent un GPS).
    """
    champs = dict(champs)
    if champ_lieu not in champs or (champs.get("latitude") is not None and champs.get("longitude") is not None):
        return champs
    champs.pop("latitude", None)
    champs.pop("longitude", None)
    lieu = champs[champ_lieu]
    deja_place = objet is not None and objet.latitude is not None and objet.longitude is not None
    if not deja_place or _normaliser(lieu) != _normaliser(getattr(objet, champ_lieu)):
        position = coordonnees_ville(lieu)
        if position:
            champs["latitude"], champs["longitude"] = position
    return champs
