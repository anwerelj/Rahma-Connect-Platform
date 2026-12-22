"""Stock et vérification des associations (BF5, BF8). Les besoins (BF4) sont dans services/besoins.py."""

from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from ..data import traduire_nom_lazy
from ..models import Besoin, MouvementStock, Priorite, ProfilAssociation, Stock, Utilisateur
from ._commun import _exiger_role, _verrouiller
from .errors import ActionRefusee, PermissionRefusee
from .tracking import notifier


def _verifier_seuil_stock(stock):
    """Signale un stock faible et augmente la priorité des besoins actifs associés (§6.1)."""
    if stock.stock_min <= 0 or not stock.est_faible or stock.association is None:
        return
    Besoin.objects.filter(
        association=stock.association,
        categorie=stock.categorie,
        statut=Besoin.Statut.ACTIF,
        priorite__in=(Priorite.FAIBLE, Priorite.MOYENNE),
    ).update(priorite=Priorite.ELEVEE)
    notifier(
        stock.association,
        gettext_lazy("Stock faible : %(nom)s"),
        gettext_lazy("Le stock « %(nom)s » est à %(quantite)s unité(s) (minimum : %(minimum)s)."),
        reverse("asso_stock"),
        nom=traduire_nom_lazy(stock.nom), quantite=stock.quantite_actuelle, minimum=stock.stock_min,
    )


@transaction.atomic
def creer_stock(association, *, nom, categorie, quantite_actuelle=0, stock_min=0, stock_max=0):
    _exiger_role(association, Utilisateur.Role.ASSOCIATION)
    nom = nom.strip()
    if not nom:
        raise ActionRefusee(_("Le nom de l'article est obligatoire."))
    if quantite_actuelle < 0 or stock_min < 0 or stock_max < 0:
        raise ActionRefusee(_("Les quantités ne peuvent pas être négatives."))
    if stock_max > 0 and stock_min > stock_max:
        raise ActionRefusee(_("Le stock minimum ne peut pas dépasser le stock maximum."))
    if Stock.objects.filter(association=association, nom__iexact=nom).exists():
        raise ActionRefusee(_("Un article avec ce nom existe déjà dans votre stock."))
    try:
        stock = Stock.objects.create(
            association=association,
            nom=nom,
            categorie=categorie,
            quantite_actuelle=quantite_actuelle,
            stock_min=stock_min,
            stock_max=stock_max,
        )
    except IntegrityError:
        raise ActionRefusee(_("Un article avec ce nom existe déjà dans votre stock."))
    if quantite_actuelle > 0:
        MouvementStock.objects.create(
            stock=stock,
            type=MouvementStock.Type.ENTREE,
            quantite=quantite_actuelle,
            auteur=association,
        )
    _verifier_seuil_stock(stock)
    return stock


@transaction.atomic
def enregistrer_mouvement_stock(stock_id, type_mouvement, quantite, acteur):
    _exiger_role(acteur, Utilisateur.Role.ASSOCIATION)
    if type_mouvement not in MouvementStock.Type.values:
        raise ActionRefusee(_("Type de mouvement invalide."))
    stock = _verrouiller(Stock, stock_id)
    if not acteur.is_admin and stock.association_id != acteur.id:
        raise PermissionRefusee(_("Ce stock appartient à une autre association."))

    if type_mouvement == MouvementStock.Type.ENTREE:
        if quantite <= 0:
            raise ActionRefusee(_("La quantité d'entrée doit être positive."))
        delta = quantite
        stock.quantite_actuelle += quantite
    elif type_mouvement == MouvementStock.Type.SORTIE:
        if quantite <= 0:
            raise ActionRefusee(_("La quantité de sortie doit être positive."))
        if quantite > stock.quantite_actuelle:
            raise ActionRefusee(_("Quantité insuffisante en stock."))
        delta = -quantite
        stock.quantite_actuelle -= quantite
    else:  # AJUSTEMENT : fixe la nouvelle quantité exacte
        if quantite < 0:
            raise ActionRefusee(_("La quantité ajustée ne peut pas être négative."))
        delta = quantite - stock.quantite_actuelle
        stock.quantite_actuelle = quantite

    stock.save(update_fields=["quantite_actuelle"])
    MouvementStock.objects.create(
        stock=stock, type=type_mouvement, quantite=delta, auteur=acteur,
    )
    _verifier_seuil_stock(stock)
    return stock


@transaction.atomic
def modifier_seuils_stock(stock_id, acteur, *, stock_min, stock_max):
    _exiger_role(acteur, Utilisateur.Role.ASSOCIATION)
    if stock_min < 0 or stock_max < 0:
        raise ActionRefusee(_("Les seuils ne peuvent pas être négatifs."))
    if stock_max > 0 and stock_min > stock_max:
        raise ActionRefusee(_("Le stock minimum ne peut pas dépasser le stock maximum."))
    stock = _verrouiller(Stock, stock_id)
    if not acteur.is_admin and stock.association_id != acteur.id:
        raise PermissionRefusee(_("Ce stock appartient à une autre association."))
    stock.stock_min = stock_min
    stock.stock_max = stock_max
    stock.save(update_fields=["stock_min", "stock_max"])
    _verifier_seuil_stock(stock)
    return stock


def _stock_dons_recus(association, categorie):
    """Article de stock dédié aux dons reçus d'une catégorie.

    Les dons reçus ne sont jamais mélangés avec les articles que l'association
    gère à la main (ex. des manteaux comptés dans « Couvertures »).
    """
    nom = f"{categorie.nom} (dons reçus)"
    stock = Stock.objects.select_for_update().filter(association=association, nom=nom).first()
    if stock is None:
        try:
            with transaction.atomic():
                stock = Stock.objects.create(association=association, nom=nom, categorie=categorie)
        except IntegrityError:
            stock = Stock.objects.select_for_update().get(association=association, nom=nom)
    return stock


def synchroniser_stock_don(don, type_mouvement, association, acteur):
    """Met à jour le stock de l'association lors de la réception ou distribution d'un don.

    - Un don réservé pour la demande d'un bénéficiaire (BF3) ne fait pas partie
      du stock de l'association : il est destiné à ce bénéficiaire, donc aucun
      mouvement n'est enregistré (sinon le stock resterait gonflé).
    - Réception : entrée dans l'article « <Catégorie> (dons reçus) ».
    - Distribution : sortie de l'article où le don était entré.
    - Chaque don n'entre et ne sort qu'une seule fois.
    """
    from .demandes import demande_liee_au_don  # import local : évite un import circulaire

    if association is None or association.role != Utilisateur.Role.ASSOCIATION:
        return None
    if demande_liee_au_don(don) is not None:
        return None
    deja = MouvementStock.objects.filter(don=don, type=type_mouvement).exists()
    if deja:
        return None

    if type_mouvement == MouvementStock.Type.ENTREE:
        stock = _stock_dons_recus(association, don.categorie)
        stock.quantite_actuelle += don.quantite
        champs = ["quantite_actuelle"]
        if stock.stock_max and stock.quantite_actuelle > stock.stock_max:
            stock.stock_max = stock.quantite_actuelle
            champs.append("stock_max")
        stock.save(update_fields=champs)
        MouvementStock.objects.create(
            stock=stock, type=MouvementStock.Type.ENTREE,
            quantite=don.quantite, don=don, auteur=acteur,
        )
        _verifier_seuil_stock(stock)
        return stock

    if type_mouvement == MouvementStock.Type.SORTIE:
        entree = MouvementStock.objects.filter(don=don, type=MouvementStock.Type.ENTREE).first()
        if entree is None:
            return None
        stock = _verrouiller(Stock, entree.stock_id)
        sortie = min(stock.quantite_actuelle, don.quantite)
        if sortie <= 0:
            return None
        stock.quantite_actuelle -= sortie
        stock.save(update_fields=["quantite_actuelle"])
        MouvementStock.objects.create(
            stock=stock, type=MouvementStock.Type.SORTIE,
            quantite=-sortie, don=don, auteur=acteur,
        )
        _verifier_seuil_stock(stock)
        return stock
    return None


@transaction.atomic
def verifier_association(profil_id, acteur, statut):
    """Un administrateur vérifie ou refuse le profil d'une association."""
    _exiger_role(acteur, Utilisateur.Role.ADMIN)
    if statut not in (ProfilAssociation.Verification.VERIFIEE, ProfilAssociation.Verification.REFUSEE):
        raise ActionRefusee(_("Statut de vérification invalide."))

    profil = _verrouiller(ProfilAssociation, profil_id)
    if profil.statut_verification == statut:
        return profil

    profil.statut_verification = statut
    profil.verifiee_par = acteur
    profil.date_verification = timezone.now()
    profil.save(update_fields=("statut_verification", "verifiee_par", "date_verification"))

    if statut == ProfilAssociation.Verification.VERIFIEE:
        notifier(
            profil.utilisateur,
            gettext_lazy("Association vérifiée"),
            gettext_lazy("Votre association est vérifiée. Vous pouvez maintenant examiner les demandes d'aide."),
            reverse("asso_demandes"),
        )
    else:
        notifier(
            profil.utilisateur,
            gettext_lazy("Vérification de l'association refusée"),
            gettext_lazy("La vérification de votre association a été refusée. "
                         "Contactez l'administration pour plus d'informations."),
            reverse("profil"),
        )
    return profil
