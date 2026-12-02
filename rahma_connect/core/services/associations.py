"""Besoins et stock des associations (BF4, BF5)."""

from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from ..models import Besoin, MouvementStock, Priorite, ProfilAssociation, Stock, Utilisateur
from ._commun import _exiger_role, _verrouiller
from .errors import ActionRefusee, PermissionRefusee
from .tracking import notifier


def creer_besoin(association, *, categorie, description, quantite, priorite, localisation, demande=None):
    _exiger_role(association, Utilisateur.Role.ASSOCIATION)
    return Besoin.objects.create(
        association=association, categorie=categorie, description=description,
        quantite=quantite, priorite=priorite, localisation=localisation, demande=demande,
    )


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
        f"Stock faible : {stock.nom}",
        f"Le stock « {stock.nom} » est à {stock.quantite_actuelle} unité(s) "
        f"(minimum : {stock.stock_min}).",
        reverse("asso_stock"),
    )


@transaction.atomic
def creer_stock(association, *, nom, categorie, quantite_actuelle=0, stock_min=0, stock_max=0):
    _exiger_role(association, Utilisateur.Role.ASSOCIATION)
    nom = nom.strip()
    if not nom:
        raise ActionRefusee("Le nom de l'article est obligatoire.")
    if quantite_actuelle < 0 or stock_min < 0 or stock_max < 0:
        raise ActionRefusee("Les quantités ne peuvent pas être négatives.")
    if stock_max > 0 and stock_min > stock_max:
        raise ActionRefusee("Le stock minimum ne peut pas dépasser le stock maximum.")
    if Stock.objects.filter(association=association, nom__iexact=nom).exists():
        raise ActionRefusee("Un article avec ce nom existe déjà dans votre stock.")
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
        raise ActionRefusee("Un article avec ce nom existe déjà dans votre stock.")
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
        raise ActionRefusee("Type de mouvement invalide.")
    stock = _verrouiller(Stock, stock_id)
    if not acteur.is_admin and stock.association_id != acteur.id:
        raise PermissionRefusee("Ce stock appartient à une autre association.")

    if type_mouvement == MouvementStock.Type.ENTREE:
        if quantite <= 0:
            raise ActionRefusee("La quantité d'entrée doit être positive.")
        delta = quantite
        stock.quantite_actuelle += quantite
    elif type_mouvement == MouvementStock.Type.SORTIE:
        if quantite <= 0:
            raise ActionRefusee("La quantité de sortie doit être positive.")
        if quantite > stock.quantite_actuelle:
            raise ActionRefusee("Quantité insuffisante en stock.")
        delta = -quantite
        stock.quantite_actuelle -= quantite
    else:  # AJUSTEMENT : fixe la nouvelle quantité exacte
        if quantite < 0:
            raise ActionRefusee("La quantité ajustée ne peut pas être négative.")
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
        raise ActionRefusee("Les seuils ne peuvent pas être négatifs.")
    if stock_max > 0 and stock_min > stock_max:
        raise ActionRefusee("Le stock minimum ne peut pas dépasser le stock maximum.")
    stock = _verrouiller(Stock, stock_id)
    if not acteur.is_admin and stock.association_id != acteur.id:
        raise PermissionRefusee("Ce stock appartient à une autre association.")
    stock.stock_min = stock_min
    stock.stock_max = stock_max
    stock.save(update_fields=["stock_min", "stock_max"])
    _verifier_seuil_stock(stock)
    return stock


def synchroniser_stock_don(don, type_mouvement, association, acteur):
    """Met à jour le stock de l'association lors de la réception ou distribution d'un don."""
    if association is None or association.role != Utilisateur.Role.ASSOCIATION:
        return None
    stock = (
        Stock.objects.select_for_update()
        .filter(association=association, categorie=don.categorie)
        .order_by("pk")
        .first()
    )
    if type_mouvement == MouvementStock.Type.ENTREE:
        if stock is None:
            nom_stock = don.categorie.nom
            if Stock.objects.filter(association=association, nom=nom_stock).exists():
                nom_stock = f"{don.categorie.nom} #{don.categorie_id}"
            stock = Stock.objects.create(
                association=association,
                nom=nom_stock,
                categorie=don.categorie,
                quantite_actuelle=0,
                stock_min=0,
                stock_max=max(100, don.quantite),
            )
        stock.quantite_actuelle += don.quantite
        if stock.stock_max and stock.quantite_actuelle > stock.stock_max:
            stock.stock_max = stock.quantite_actuelle
            stock.save(update_fields=["quantite_actuelle", "stock_max"])
        else:
            stock.save(update_fields=["quantite_actuelle"])
        MouvementStock.objects.create(
            stock=stock, type=MouvementStock.Type.ENTREE,
            quantite=don.quantite, don=don, auteur=acteur,
        )
        _verifier_seuil_stock(stock)
        return stock

    if type_mouvement == MouvementStock.Type.SORTIE and stock is not None and stock.quantite_actuelle > 0:
        sortie = min(stock.quantite_actuelle, don.quantite)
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
        raise ActionRefusee("Statut de vérification invalide.")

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
            "Association vérifiée",
            "Votre association est vérifiée. Vous pouvez maintenant examiner les demandes d'aide.",
            reverse("asso_demandes"),
        )
    else:
        notifier(
            profil.utilisateur,
            "Vérification de l'association refusée",
            "La vérification de votre association a été refusée. Contactez l'administration pour plus d'informations.",
            reverse("profil"),
        )
    return profil
