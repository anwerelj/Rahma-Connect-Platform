"""Mise en forme des objets de la base dans le format attendu par l'application mobile."""

from django.utils import timezone

from core import services
from core.services.geo import distance_entre

from .traductions import (
    CRITERES, OBJETS, ROLES, STATUT_BESOIN, STATUT_DEMANDE, STATUT_DON, STATUT_MISSION, STATUT_RESERVATION,
    STATUT_SIGNALEMENT, URGENCE,
)


def _nombre(valeur, decimales=None):
    if valeur is None:
        return None
    return float(valeur) if decimales is None else round(float(valeur), decimales)


def utilisateur(u):
    est_association = u.role == "association"
    return {
        "id": u.pk, "email": u.email, "full_name": u.nom, "role": ROLES[u.role], "phone": u.telephone,
        # Dans la base commune, le nom du compte d'une association est le nom de l'association.
        "organization_name": u.nom if est_association else "",
        "address": u.adresse or u.ville, "latitude": _nombre(u.latitude), "longitude": _nombre(u.longitude),
        "language": u.langue or "fr",
        "is_verified": services.association_verifiee(u) if est_association else True,
        "created_at": u.date_joined,
    }


def utilisateur_admin(u):
    return {
        **utilisateur(u), "is_active": u.is_active, "last_login": u.last_login,
        "activity": {
            "donations": u.dons.count(), "requests": u.demandes.count(),
            "reservations": u.reservations.count(), "deliveries": u.missions.count(),
        },
    }


def categorie(c):
    return {"id": c.pk, "name": c.nom, "slug": "", "icon": "", "is_food": c.nom == "Alimentation",
            "is_active": c.active}


def _jours_restants(d):
    return None if d.date_limite is None else (d.date_limite - timezone.localdate()).days


def don(d, request, distance=None):
    user = request.user
    jours = _jours_restants(d)
    photos = [request.build_absolute_uri(d.photo.url)] if d.photo else []
    # Avant réservation, une association voit la zone (~1 km), pas l'adresse exacte du donateur (BF9).
    zone = user.role == "association" and d.statut == "DISPONIBLE"
    return {
        "id": d.pk, "reference": d.ref, "title": d.titre, "description": d.description,
        "category": d.categorie_id, "category_name": d.categorie.nom, "quantity": d.quantite, "unit": "unité(s)",
        "condition": d.etat, "condition_label": d.get_etat_display(),
        "photo": photos[0] if photos else None, "photos": photos,
        "address": "" if zone else d.localisation,
        "latitude": _nombre(d.latitude, 2 if zone else None), "longitude": _nombre(d.longitude, 2 if zone else None),
        "expiry_date": d.date_limite, "status": STATUT_DON[d.statut], "status_label": d.get_statut_display(),
        "donor_name": d.donateur.nom, "days_before_expiry": jours,
        # Risque de gaspillage : monte pendant les 7 derniers jours avant la date limite.
        "waste_risk": 0 if jours is None else round(min(1, max(0, 1 - jours / 7)), 2),
        "distance_km": distance, "created_at": d.date_publication,
    }


def don_recommande(d, request):
    fiche = don(d, request, d.distance_km)
    return {
        "donation": fiche, "score": d.score, "distance_km": d.distance_km, "waste_risk": fiche["waste_risk"],
        "criteria": criteres(d.criteres),
    }


def criteres(liste):
    return {CRITERES[c["cle"]]: c["pct"] for c in liste}


def demande(d, user):
    # Confidentialité : seuls l'intéressé, l'association en charge et l'administrateur voient l'identité.
    visible = user.is_admin or user.pk in (d.beneficiaire_id, d.association_id)
    return {
        "id": d.pk, "title": d.titre, "reason": d.motif if d.motif in d.description else f"{d.motif}\n{d.description}",
        "category": d.categorie_id, "category_name": d.categorie.nom, "quantity": d.quantite,
        "urgency": URGENCE[d.priorite], "status": STATUT_DEMANDE[d.statut], "status_label": d.get_statut_display(),
        "rejection_reason": d.motif_refus, "association": d.association_id,
        "association_name": d.association.nom if d.association else None,
        "beneficiary_name": d.beneficiaire.nom if visible else None,
        "beneficiary_phone": d.beneficiaire.telephone if visible else None,
        "can_confirm": d.statut == "EN_LIVRAISON", "created_at": d.date_creation,
    }


def besoin(b):
    return {
        "id": b.pk, "title": b.description, "description": b.description, "category": b.categorie_id,
        "category_name": b.categorie.nom, "quantity": b.quantite, "received_quantity": b.quantite_recue,
        "urgency": URGENCE[b.priorite], "priority": URGENCE[b.priorite] * 10, "status": STATUT_BESOIN[b.statut],
        "association_name": b.association.nom if b.association else "", "created_at": b.date_creation,
    }


def reservation(r, request):
    mission = r.don.missions.first()
    statut = STATUT_RESERVATION[r.statut]
    libelle = r.get_statut_display()
    if r.statut == "CONFIRMEE" and r.don.statut in ("RECU", "DISTRIBUE"):
        statut, libelle = "COMPLETED", r.don.get_statut_display()
    return {
        "id": r.pk, "donation": r.don_id, "donation_detail": don(r.don, request),
        "association": r.association_id, "association_name": r.association.nom,
        "request": r.demande_id, "need": r.besoin_id, "status": statut, "status_label": libelle, "score": None,
        "delivery_id": mission.pk if mission else None,
        "delivery_status": STATUT_MISSION[mission.statut] if mission else None,
        "created_at": r.date_creation,
    }


def mission(m, user):
    a = m.association
    # Position arrondie à ~100 m tant que le livreur n'a pas accepté la mission, comme sur le site.
    precision = 3 if user.role == "logistique" and m.livreur_id != user.pk else None
    a_collecter = m.statut in ("CREE", "ACCEPTE", "EN_ROUTE")
    return {
        "id": m.pk, "status": STATUT_MISSION[m.statut], "status_label": m.get_statut_display(),
        "donation": m.don_id, "donation_title": m.don.titre, "donation_reference": m.don.ref,
        "donation_quantity": m.don.quantite, "association_name": a.nom if a else "",
        "pickup_address": m.point_collecte, "pickup_lat": _nombre(m.don.latitude, precision),
        "pickup_lng": _nombre(m.don.longitude, precision),
        "dropoff_address": m.point_livraison, "dropoff_lat": _nombre(a.latitude if a else None),
        "dropoff_lng": _nombre(a.longitude if a else None),
        "partner": m.livreur_id, "partner_name": m.livreur.nom if m.livreur else None,
        "trip_km": _nombre(m.distance_km, 1),
        "distance_km": distance_entre(user, m.don) if user.role == "logistique" and a_collecter else None,
        "created_at": m.date_creation,
    }


def stock(s):
    return {
        "id": s.pk, "category": s.categorie_id, "category_name": s.categorie.nom, "name": s.nom,
        "current": s.quantite_actuelle, "minimum": s.stock_min, "maximum": s.stock_max, "is_low": s.est_faible,
        "association_name": s.association.nom if s.association else "",
    }


def notification(n):
    return {"id": n.pk, "title": n.titre, "body": n.message, "kind": n.lien, "is_read": n.lue, "created_at": n.date}


def signalement(s):
    genre, objet = ("donation", s.don_id) if s.don_id else ("request", s.demande_id) if s.demande_id else ("other", None)
    return {
        "id": s.pk, "kind": genre, "object_id": objet, "reason": s.description or s.motif,
        "status": STATUT_SIGNALEMENT[s.statut], "admin_note": "", "author_name": s.auteur.nom, "created_at": s.date,
    }


def ligne_historique(h):
    genre, statuts = OBJETS[h.objet_type]
    return {
        "id": h.pk, "kind": genre, "object_id": h.objet_id,
        "from_status": statuts.get(h.ancien_statut, h.ancien_statut),
        "to_status": statuts.get(h.nouveau_statut, h.nouveau_statut),
        "actor_name": h.acteur.nom if h.acteur else None, "note": h.commentaire, "created_at": h.date,
    }
