"""
API mobile — stock des associations (BF5), QR code des dons (BF11),
signalements et administration (BF8).

Mêmes règles que le web : toutes les écritures passent par core.services.
"""

from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.urls import reverse
from rest_framework import generics, status
from rest_framework.response import Response
from rest_framework.views import APIView

from .. import services
from ..models import MouvementStock, Signalement, Stock, Utilisateur
from .serializers_gestion import (
    CategorieAdminSerializer,
    ChangementRoleSerializer,
    MouvementStockEcritureSerializer,
    MouvementStockSerializer,
    SeuilsStockSerializer,
    SignalementEcritureSerializer,
    SignalementSerializer,
    StockSerializer,
    TraitementSignalementSerializer,
    VerificationAssociationSerializer,
)
from .views import _refus

R = Utilisateur.Role


def _introuvable():
    return Response({"detail": "Élément introuvable."}, status=status.HTTP_404_NOT_FOUND)


def _executer(action):
    """Appelle un service et traduit ses erreurs en réponses HTTP (400 / 403 / 404)."""
    try:
        return action(), None
    except services.Introuvable:
        return None, _introuvable()
    except services.ActionRefusee as exc:
        return None, _refus(exc)


def _stocks_visibles(user):
    qs = Stock.objects.select_related("categorie")
    return qs if user.is_admin else qs.filter(association=user)


# Stock (associations)

class StockListCreateView(generics.ListAPIView):
    """
    GET  : articles du stock de l'association connectée.
    POST : {nom, categorie, quantite_actuelle?, stock_min?, stock_max?} — nouvel article.
    """

    serializer_class = StockSerializer

    def list(self, request, *args, **kwargs):
        if not request.user.has_role(R.ASSOCIATION):
            return _refus(services.PermissionRefusee())
        return super().list(request, *args, **kwargs)

    def get_queryset(self):
        return _stocks_visibles(self.request.user)

    def post(self, request):
        if request.user.role != R.ASSOCIATION:
            return _refus(services.PermissionRefusee("Un article de stock doit être créé depuis un compte association."))
        serializer = StockSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        stock, erreur = _executer(lambda: services.creer_stock(request.user, **serializer.validated_data))
        if erreur:
            return erreur
        return Response(StockSerializer(stock).data, status=status.HTTP_201_CREATED)


class StockDetailView(APIView):
    """
    GET   : un article du stock.
    PATCH : {stock_min?, stock_max?} — modifier les seuils d'alerte.
    """

    def _stock(self, request, pk):
        return get_object_or_404(_stocks_visibles(request.user), pk=pk)

    def get(self, request, pk):
        return Response(StockSerializer(self._stock(request, pk)).data)

    def patch(self, request, pk):
        stock = self._stock(request, pk)
        serializer = SeuilsStockSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        seuils = {"stock_min": stock.stock_min, "stock_max": stock.stock_max, **serializer.validated_data}
        stock, erreur = _executer(lambda: services.modifier_seuils_stock(pk, request.user, **seuils))
        if erreur:
            return erreur
        return Response(StockSerializer(stock).data)


class StockMouvementView(APIView):
    """POST {type: ENTREE|SORTIE|AJUSTEMENT, quantite} — enregistrer un mouvement sur un article."""

    def post(self, request, pk):
        get_object_or_404(_stocks_visibles(request.user), pk=pk)
        serializer = MouvementStockEcritureSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        stock, erreur = _executer(
            lambda: services.enregistrer_mouvement_stock(pk, data["type"], data["quantite"], request.user)
        )
        if erreur:
            return erreur
        return Response(StockSerializer(stock).data, status=status.HTTP_201_CREATED)


class MouvementsStockView(generics.ListAPIView):
    """GET : historique des mouvements de stock (plus récents d'abord). Paramètre : ?stock=<id>."""

    serializer_class = MouvementStockSerializer

    def list(self, request, *args, **kwargs):
        if not request.user.has_role(R.ASSOCIATION):
            return _refus(services.PermissionRefusee())
        return super().list(request, *args, **kwargs)

    def get_queryset(self):
        qs = MouvementStock.objects.select_related("stock", "don", "auteur")
        if not self.request.user.is_admin:
            qs = qs.filter(stock__association=self.request.user)
        stock = self.request.query_params.get("stock", "")
        if stock.isdigit():
            qs = qs.filter(stock_id=int(stock))
        return qs


# QR code d'un don

class DonQrCodeView(APIView):
    """GET : QR code SVG du don (référence + lien). Mêmes droits que la fiche du don."""

    def get(self, request, pk):
        if not request.user.has_role(R.DONATEUR, R.ASSOCIATION, R.LOGISTIQUE):
            return _refus(services.PermissionRefusee())
        don = get_object_or_404(services.dons_visibles(request.user), pk=pk)
        url = request.build_absolute_uri(reverse("don_detail", args=[don.pk]))
        response = HttpResponse(services.qr_code_don_svg(don, url), content_type="image/svg+xml")
        response["Content-Disposition"] = f'inline; filename="{don.ref}.svg"'
        return response


# Signalements

class SignalementListCreateView(generics.ListAPIView):
    """
    GET  : mes signalements (administrateur : tous). Paramètre : ?statut=OUVERT|EN_COURS|TRAITE.
    POST : {motif, description?, don?, demande?} — signaler un problème.
    """

    serializer_class = SignalementSerializer

    def get_queryset(self):
        qs = Signalement.objects.select_related("auteur")
        if not self.request.user.is_admin:
            qs = qs.filter(auteur=self.request.user)
        statut = self.request.query_params.get("statut", "")
        if statut in Signalement.Statut.values:
            qs = qs.filter(statut=statut)
        return qs

    def post(self, request):
        serializer = SignalementEcritureSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        # On ne peut signaler qu'un don ou une demande que l'on a le droit de voir.
        don = demande = None
        if data.get("don") is not None:
            don = get_object_or_404(services.dons_visibles(request.user), pk=data["don"])
        if data.get("demande") is not None:
            demande = get_object_or_404(services.demandes_visibles(request.user), pk=data["demande"])
        signalement, erreur = _executer(lambda: services.creer_signalement(
            request.user, motif=data["motif"], description=data["description"], don=don, demande=demande,
        ))
        if erreur:
            return erreur
        return Response(SignalementSerializer(signalement).data, status=status.HTTP_201_CREATED)


class SignalementTraiterView(APIView):
    """POST {statut: EN_COURS|TRAITE} — l'administrateur fait avancer un signalement."""

    def post(self, request, pk):
        serializer = TraitementSignalementSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        signalement, erreur = _executer(
            lambda: services.traiter_signalement(pk, request.user, serializer.validated_data["statut"])
        )
        if erreur:
            return erreur
        return Response(SignalementSerializer(signalement).data)


# Administration

class AdminUtilisateurStatutView(APIView):
    """POST — bloquer / débloquer un compte (bascule). Réponse : {id, is_active}."""

    def post(self, request, pk):
        cible, erreur = _executer(lambda: services.basculer_statut_utilisateur(pk, request.user))
        if erreur:
            return erreur
        return Response({"id": cible.pk, "is_active": cible.is_active})


class AdminUtilisateurRoleView(APIView):
    """POST {role} — changer le rôle d'un compte sans activité. Réponse : {id, role}."""

    def post(self, request, pk):
        if not request.user.is_admin:
            return _refus(services.PermissionRefusee())
        serializer = ChangementRoleSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        cible, erreur = _executer(lambda: services.changer_role(pk, serializer.validated_data["role"], request.user))
        if erreur:
            return erreur
        return Response({"id": cible.pk, "role": cible.role})


class AdminCategorieCreateView(APIView):
    """POST {nom, description?} — ajouter une catégorie."""

    def post(self, request):
        serializer = CategorieAdminSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        categorie, erreur = _executer(lambda: services.creer_categorie(request.user, **serializer.validated_data))
        if erreur:
            return erreur
        return Response(CategorieAdminSerializer(categorie).data, status=status.HTTP_201_CREATED)


class AdminCategorieStatutView(APIView):
    """POST — activer / désactiver une catégorie (bascule)."""

    def post(self, request, pk):
        if not request.user.is_admin:
            return _refus(services.PermissionRefusee())
        categorie, erreur = _executer(lambda: services.basculer_categorie(pk, request.user))
        if erreur:
            return erreur
        return Response(CategorieAdminSerializer(categorie).data)


class AdminVerificationAssociationView(APIView):
    """POST {statut: VERIFIEE|REFUSEE} — vérifier le profil d'une association (id du profil)."""

    def post(self, request, pk):
        serializer = VerificationAssociationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        profil, erreur = _executer(
            lambda: services.verifier_association(pk, request.user, serializer.validated_data["statut"])
        )
        if erreur:
            return erreur
        return Response({"id": profil.pk, "statut_verification": profil.statut_verification})
