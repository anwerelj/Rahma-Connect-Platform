"""Réservations de dons (BF4) et missions de livraison (BF6)."""

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from ..models import Besoin, DemandeAide, Don, Mission, Reservation, Utilisateur
from ._commun import _exiger_association_verifiee, _exiger_role, _verrouiller
from .besoins import actualiser_besoin_du_don, verifier_besoin_pour_reservation
from .demandes import avancer_demande_liee, verifier_demande_pour_reservation
from .errors import ActionRefusee, PermissionRefusee
from .geo import distance_entre
from .tracking import changer_statut, enregistrer_historique, notifier

R = Utilisateur.Role


# ---------------------------------------------------------------------------
# Réservations
# ---------------------------------------------------------------------------

@transaction.atomic
def reserver_don(don_id, association, demande=None, besoin=None):
    """L'association réserve un don disponible ; le donateur doit confirmer.

    `demande` (objet ou id) : demande d'aide validée que ce don doit couvrir (BF3).
    `besoin` (objet ou id) : besoin actif de l'association auquel ce don répond (BF4).
    """
    _exiger_association_verifiee(association, _("réserver des dons"))
    if demande is not None:
        demande = _verrouiller(DemandeAide, getattr(demande, "pk", demande))
        verifier_demande_pour_reservation(demande, association)
    if besoin is not None:
        besoin = _verrouiller(Besoin, getattr(besoin, "pk", besoin))
    don = _verrouiller(Don, don_id)
    if besoin is not None:
        verifier_besoin_pour_reservation(besoin, don, association)
    if don.statut != Don.Statut.DISPONIBLE:
        raise ActionRefusee(_("Ce don n'est plus disponible."))
    if don.est_expire:
        raise ActionRefusee(_("La date limite de ce don est dépassée."))
    try:
        with transaction.atomic():
            reservation = Reservation.objects.create(
                don=don, association=association, demande=demande, besoin=besoin, quantite=don.quantite,
            )
    except IntegrityError:
        raise ActionRefusee(_("Ce don est déjà réservé par une autre association."))
    enregistrer_historique(reservation, "", reservation.statut, association)
    changer_statut(don, Don.Statut.RESERVE, association, f"Réservation #{reservation.pk}")
    notifier(
        don.donateur, gettext_lazy("Don réservé : %(don)s"),
        gettext_lazy("L'association « %(nom)s » a réservé votre don « %(don)s » (%(quantite)s unité(s)). "
                     "Connectez-vous pour accepter ou refuser la réservation."),
        reverse("reservations"), email=True,
        nom=association.nom, don=don.titre, quantite=reservation.quantite,
    )
    return reservation


@transaction.atomic
def repondre_reservation(reservation_id, code, acteur):
    """Le donateur accepte (CONFIRMEE) ou refuse (REFUSEE) une réservation."""
    if code not in (Reservation.Statut.CONFIRMEE, Reservation.Statut.REFUSEE):
        raise ActionRefusee()
    _exiger_role(acteur, R.DONATEUR)
    reservation = _verrouiller(Reservation, reservation_id)
    don = _verrouiller(Don, reservation.don_id)
    if reservation.statut != Reservation.Statut.EN_ATTENTE or don.statut != Don.Statut.RESERVE:
        raise ActionRefusee(_("Cette réservation a déjà reçu une réponse."))
    if not acteur.is_admin and don.donateur_id != acteur.id:
        raise PermissionRefusee(_("Ce don ne vous appartient pas."))

    reservation.date_reponse = timezone.now()
    changer_statut(reservation, code, acteur, champs=("date_reponse",))
    if code == Reservation.Statut.REFUSEE:
        # La demande liée éventuelle reste « Validée » : l'association peut chercher un autre don.
        changer_statut(don, Don.Statut.DISPONIBLE, acteur, "Réservation refusée par le donateur")
    else:
        avancer_demande_liee(reservation.demande_id, DemandeAide.Statut.DON_TROUVE, acteur,
                             f"Réservation #{reservation.pk} acceptée")

    if code == Reservation.Statut.CONFIRMEE:
        titre = gettext_lazy("Réservation acceptée")
        message = gettext_lazy("Le donateur a accepté votre réservation pour le don « %(don)s ».")
    else:
        titre = gettext_lazy("Réservation refusée")
        message = gettext_lazy("Le donateur a refusé votre réservation pour le don « %(don)s ».")
    notifier(
        reservation.association, titre, message,
        reverse("asso_distribution"), email=True, don=don.titre,
    )
    return reservation


# ---------------------------------------------------------------------------
# Missions de livraison
# ---------------------------------------------------------------------------

def missions_visibles(user):
    """
    Livreur : missions libres + les siennes ; association : celles de ses dons ; admin : toutes.
    """
    qs = Mission.objects.select_related("don", "association", "livreur")
    if user.is_admin:
        return qs
    if user.role == R.LOGISTIQUE:
        return qs.filter(Q(livreur__isnull=True) | Q(livreur=user))
    if user.role == R.ASSOCIATION:
        return qs.filter(association=user)
    return qs.none()


def avec_distance_livreur(missions, user):
    """
    Ajoute à chaque mission `distance_livreur_km` : de la position enregistrée de `user`
    au point de collecte. None si une position manque ou si le don est déjà récupéré.
    """
    M = Mission.Statut
    missions = list(missions)
    for mission in missions:
        a_collecter = mission.statut in (M.CREE, M.ACCEPTE, M.EN_ROUTE)
        mission.distance_livreur_km = distance_entre(user, mission.don) if a_collecter else None
    return missions


def missions_libres(user):
    """Missions sans livreur, les plus proches de `user` d'abord (distance inconnue : à la fin)."""
    missions = avec_distance_livreur(missions_visibles(user).filter(livreur__isnull=True), user)
    missions.sort(key=lambda m: (m.distance_livreur_km is None, m.distance_livreur_km or 0))
    return missions


@transaction.atomic
def creer_mission(don_id, acteur):
    """L'association crée une mission pour un don dont la réservation est confirmée."""
    _exiger_role(acteur, R.ASSOCIATION)
    don = _verrouiller(Don, don_id)
    reservation = (
        Reservation.objects.filter(don=don, statut=Reservation.Statut.CONFIRMEE)
        .select_related("association").first()
    )
    if don.statut != Don.Statut.RESERVE or reservation is None:
        raise ActionRefusee(_("La réservation de ce don n'est pas encore confirmée."))
    if not acteur.is_admin and reservation.association_id != acteur.id:
        raise PermissionRefusee(_("Ce don est réservé par une autre association."))
    if don.missions.exists():
        raise ActionRefusee(_("Une mission existe déjà pour ce don."))

    association = reservation.association
    mission = Mission.objects.create(
        don=don,
        reservation=reservation,
        association=association,
        point_collecte=don.localisation,
        point_livraison=association.adresse or association.ville or don.localisation,
        distance_km=distance_entre(don, association),
    )
    enregistrer_historique(mission, "", mission.statut, acteur)
    for livreur in Utilisateur.objects.filter(role=R.LOGISTIQUE, is_active=True):
        km = distance_entre(livreur, don)
        message = gettext_lazy("Collecte : %(collecte)s → Livraison : %(livraison)s.")
        if km is not None:
            message = gettext_lazy("Collecte : %(collecte)s (à %(km)s km de vous) → Livraison : %(livraison)s.")
        notifier(livreur, gettext_lazy("Nouvelle mission disponible"), message,
                 reverse("mission_detail", args=[mission.pk]),
                 collecte=mission.point_collecte, livraison=mission.point_livraison, km=str(km).replace(".", ","))
    return mission


# Étape suivante d'une mission : (code, libellé du bouton)
ETAPE_SUIVANTE = {
    "CREE": ("ACCEPTE", gettext_lazy("Accepter la mission")),
    "ACCEPTE": ("EN_ROUTE", gettext_lazy("Je pars vers le point de collecte")),
    "EN_ROUTE": ("RECUPERE", gettext_lazy("Confirmer la récupération du don")),
    "RECUPERE": ("EN_LIVRAISON", gettext_lazy("Démarrer la livraison")),
    "EN_LIVRAISON": ("LIVRE", gettext_lazy("Confirmer la livraison")),
}


@transaction.atomic
def avancer_mission(mission_id, code, acteur, commentaire=""):
    """Le partenaire logistique fait avancer sa mission d'une étape."""
    _exiger_role(acteur, R.LOGISTIQUE)
    mission = _verrouiller(Mission, mission_id)
    etape = ETAPE_SUIVANTE.get(mission.statut)
    if etape is None or code != etape[0]:
        raise ActionRefusee()
    if not acteur.is_admin and mission.livreur_id not in (None, acteur.id):
        raise PermissionRefusee(_("Cette mission est assignée à un autre livreur."))

    champs = []
    if mission.livreur_id is None and acteur.role == R.LOGISTIQUE:
        mission.livreur = acteur
        champs.append("livreur")
    return _appliquer_etape(mission, code, acteur, commentaire, champs)


@transaction.atomic
def confirmer_livraison_mission(mission_id, acteur, commentaire=""):
    """Le destinataire (association ou bénéficiaire) confirme la livraison (BF11).

    L'appelant (services.qrcodes) a vérifié que le don est bien destiné à `acteur`.
    """
    mission = _verrouiller(Mission, mission_id)
    if mission.statut != Mission.Statut.EN_LIVRAISON:
        raise ActionRefusee(_("Ce don n'est pas en cours de livraison."))
    _appliquer_etape(mission, Mission.Statut.LIVRE, acteur, commentaire)
    notifier(mission.livreur, gettext_lazy("Livraison confirmée"),
             gettext_lazy("%(nom)s a confirmé la livraison du don « %(don)s »."),
             reverse("mission_detail", args=[mission.pk]), nom=acteur.nom, don=mission.don.titre)
    return mission


def _appliquer_etape(mission, code, acteur, commentaire="", champs=()):
    """Enregistre l'étape d'une mission verrouillée et ses effets (don, stock, demande, notifications)."""
    champs = list(champs)
    if code == Mission.Statut.LIVRE:
        mission.date_livraison = timezone.now()
        champs.append("date_livraison")
    changer_statut(mission, code, acteur, commentaire, champs=champs)

    don = _verrouiller(Don, mission.don_id)
    if code == Mission.Statut.RECUPERE and don.statut == Don.Statut.RESERVE:
        changer_statut(don, Don.Statut.COLLECTE, acteur, commentaire or f"Mission #{mission.pk}")
        notifier(
            don.donateur,
            gettext_lazy("Don collecté : %(don)s"),
            gettext_lazy("Le partenaire logistique a récupéré votre don « %(don)s » (%(ref)s)."),
            reverse("don_detail", args=[don.pk]),
            don=don.titre, ref=don.ref,
        )
    elif code == Mission.Statut.LIVRE and don.statut == Don.Statut.COLLECTE:
        from ..models import MouvementStock
        from .associations import synchroniser_stock_don

        changer_statut(don, Don.Statut.RECU, acteur, commentaire or f"Mission #{mission.pk}")
        synchroniser_stock_don(don, MouvementStock.Type.ENTREE, mission.association, acteur)
        actualiser_besoin_du_don(don)
        if mission.association_id != acteur.id:
            notifier(mission.association, gettext_lazy("Don livré"),
                     gettext_lazy("Le don « %(don)s » a été livré."), reverse("asso_distribution"), don=don.titre)
        notifier(
            don.donateur,
            gettext_lazy("Don livré : %(don)s"),
            gettext_lazy("Votre don « %(don)s » (%(ref)s) a bien été livré au bénéficiaire.")
            if acteur.role == R.BENEFICIAIRE else
            gettext_lazy("Votre don « %(don)s » (%(ref)s) a bien été livré à l'association."),
            reverse("don_detail", args=[don.pk]),
            don=don.titre, ref=don.ref,
        )
    elif code == Mission.Statut.EN_LIVRAISON and mission.reservation_id:
        demande_id = Reservation.objects.filter(pk=mission.reservation_id).values_list("demande_id", flat=True).first()
        avancer_demande_liee(demande_id, DemandeAide.Statut.EN_LIVRAISON, acteur, f"Mission #{mission.pk}")
    elif code == Mission.Statut.ACCEPTE:
        notifier(mission.association, gettext_lazy("Mission acceptée"),
                 gettext_lazy("Un livreur a accepté la mission pour « %(don)s »."), reverse("asso_distribution"),
                 don=don.titre)
    return mission
