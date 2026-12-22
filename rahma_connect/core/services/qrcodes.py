"""
QR code unique d'un don et confirmation d'une étape par ce code (BF11).

Le partenaire logistique scanne le QR code à la collecte ; l'association ou le
bénéficiaire le scanne à la livraison. Sans scan possible, la référence du don
(RAHMA-DON-2026-0052) est saisie à la main. Partagé par le web et l'API.
"""

import re
from xml.etree import ElementTree

import qrcode
import qrcode.image.svg
from django.db import transaction
from django.utils.translation import gettext as _

from ..models import DemandeAide, Don, Mission, Reservation, Utilisateur
from .demandes import confirmer_reception_demande
from .donations import changer_statut_don
from .errors import ActionRefusee, Introuvable, PermissionRefusee
from .reservations import avancer_mission, confirmer_livraison_mission

R = Utilisateur.Role

SEPARATEUR = "|"  # contenu du QR code : « référence | lien vers la fiche »
PAR_SCAN = "Confirmé par QR code"
PAR_SAISIE = "Confirmé par saisie du code"


def qr_code_don_svg(don, url_detail):
    """Image SVG du QR code d'un don (référence et lien vers sa fiche), référence écrite dessous."""
    img = qrcode.make(
        f"{don.ref} {SEPARATEUR} {url_detail}",
        image_factory=qrcode.image.svg.SvgPathImage, box_size=10, border=2,
    )
    # Référence en clair sous le code : elle reste lisible sur l'étiquette si le scan échoue.
    svg, cote = img.get_image(), img.width + 2 * img.border
    svg.set("height", f"{cote + 4}mm")
    svg.set("viewBox", f"0 0 {cote} {cote + 4}")
    texte = ElementTree.SubElement(svg, "text", {
        "x": str(cote / 2), "y": str(cote + 1.5), "text-anchor": "middle",
        "font-family": "monospace", "font-size": "2.6",
    })
    texte.text = don.ref
    return img.to_string()


def lire_code(contenu):
    """(référence, commentaire d'historique) d'un QR code scanné ou d'une référence saisie.

    La saisie est tolérante : minuscules, espaces, tirets oubliés, zéros manquants.
    """
    reference, separateur, _lien = (contenu or "").partition(SEPARATEUR)
    reference = re.sub(r"\s+", "", reference).upper()
    if m := re.fullmatch(r"RAHMA-?DON-?(\d{4})-?(\d{1,12})", reference):
        reference = f"RAHMA-DON-{int(m[1])}-{int(m[2]):04d}"
    if not reference:
        raise ActionRefusee(_("Scannez le QR code du don ou saisissez sa référence."))
    return reference, PAR_SCAN if separateur else PAR_SAISIE


@transaction.atomic
def confirmer_par_code(contenu, acteur):
    """Confirme l'étape en cours du don désigné par `contenu` (QR code ou référence).

    L'étape dépend du rôle : collecte (livreur) ou livraison (association, bénéficiaire).
    Renvoie {operation, message, don, mission, demande} (mission / demande : None si sans objet).
    """
    etapes = {
        R.LOGISTIQUE: _confirmer_collecte,
        R.ASSOCIATION: _confirmer_livraison_association,
        R.BENEFICIAIRE: _confirmer_livraison_beneficiaire,
    }
    if acteur.role not in etapes:
        raise PermissionRefusee()
    reference, commentaire = lire_code(contenu)
    don = Don.objects.filter(ref=reference).first()
    resultat = etapes[acteur.role](don, acteur, commentaire) if don else None
    if resultat is None:
        # Même réponse pour un code inconnu et pour le don d'un autre : ne rien révéler.
        raise Introuvable(_("Aucun don à confirmer ne correspond à ce code."))
    don.refresh_from_db()
    return {"mission": None, "demande": None, **resultat, "don": don}


def _confirmer_collecte(don, livreur, commentaire):
    mission = Mission.objects.filter(don=don, livreur=livreur).first()
    if mission is None:
        return None
    if mission.statut in (Mission.Statut.CREE, Mission.Statut.ACCEPTE):
        raise ActionRefusee(_("Indiquez d'abord votre départ vers le point de collecte."))
    if mission.statut != Mission.Statut.EN_ROUTE:
        raise ActionRefusee(_("La collecte de ce don est déjà confirmée."))
    mission = avancer_mission(mission.pk, Mission.Statut.RECUPERE, livreur, commentaire)
    return {"operation": "COLLECTE", "message": _("Collecte confirmée."), "mission": mission}


def _reservation_confirmee(don, **filtres):
    return Reservation.objects.filter(don=don, statut=Reservation.Statut.CONFIRMEE, **filtres).first()


def _confirmer_livraison_association(don, association, commentaire):
    if _reservation_confirmee(don, association=association) is None:
        return None
    mission = Mission.objects.filter(don=don).first()
    if mission is not None and mission.statut == Mission.Statut.EN_LIVRAISON:
        mission = confirmer_livraison_mission(mission.pk, association, commentaire)
    elif don.statut in (Don.Statut.RECU, Don.Statut.DISTRIBUE):
        raise ActionRefusee(_("La livraison de ce don est déjà confirmée."))
    elif mission is None and don.statut == Don.Statut.COLLECTE:
        # Don remis directement par le donateur, sans mission.
        changer_statut_don(don.pk, Don.Statut.RECU, association, commentaire)
    else:
        raise ActionRefusee(_("Ce don n'est pas en cours de livraison."))
    return {"operation": "LIVRAISON", "message": _("Livraison confirmée."), "mission": mission}


def _confirmer_livraison_beneficiaire(don, beneficiaire, commentaire):
    reservation = _reservation_confirmee(don, demande__beneficiaire=beneficiaire)
    if reservation is None:
        return None
    if reservation.demande.statut == DemandeAide.Statut.RECU:
        raise ActionRefusee(_("La livraison de ce don est déjà confirmée."))
    demande = confirmer_reception_demande(reservation.demande_id, beneficiaire, commentaire)
    # Livré directement chez le bénéficiaire : la mission du livreur est terminée aussi.
    mission = Mission.objects.filter(don=don, statut=Mission.Statut.EN_LIVRAISON).first()
    if mission is not None:
        mission = confirmer_livraison_mission(mission.pk, beneficiaire, commentaire)
    return {"operation": "LIVRAISON", "message": _("Livraison confirmée."), "mission": mission, "demande": demande}
