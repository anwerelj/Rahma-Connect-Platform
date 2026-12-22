"""
API mobile — besoins des associations (BF4).

Mêmes règles que le web : toutes les écritures passent par core.services.
"""

from django.shortcuts import get_object_or_404
from rest_framework import generics, status
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .. import services
from ..models import Besoin, Utilisateur
from .serializers_besoins import (
    BesoinEcritureSerializer,
    BesoinSerializer,
    ChangementStatutBesoinSerializer,
    ReservationPourBesoinSerializer,
)
from .serializers_dons import DonCompatibleSerializer
from .serializers_logistique import ReservationSerializer
from .views_gestion import _executer


class EstAssociation(BasePermission):
    """Associations (et administrateur) uniquement."""

    message = services.PermissionRefusee.default_message

    def has_permission(self, request, view):
        return request.user.has_role(Utilisateur.Role.ASSOCIATION)


ACCES = [IsAuthenticated, EstAssociation]


def _besoin(user, pk):
    return get_object_or_404(services.besoins_visibles(user), pk=pk)


class BesoinListCreateView(generics.ListAPIView):
    """
    GET  : besoins de l'association, actifs et prioritaires d'abord. Paramètre : ?statut=
    POST : déclarer un besoin.
    """

    permission_classes = ACCES
    serializer_class = BesoinSerializer

    def get_queryset(self):
        qs = services.besoins_visibles(self.request.user)
        statut = self.request.query_params.get("statut", "")
        return qs.filter(statut=statut) if statut in Besoin.Statut.values else qs

    def post(self, request):
        serializer = BesoinEcritureSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        if request.user.is_admin:
            return Response({"detail": "Un besoin doit être déclaré depuis un compte association."},
                            status=status.HTTP_403_FORBIDDEN)
        besoin = services.creer_besoin(request.user, **serializer.validated_data)
        return Response(BesoinSerializer(_besoin(request.user, besoin.pk)).data, status=status.HTTP_201_CREATED)


class BesoinDetailView(APIView):
    """GET : détail + réservations liées. PATCH : modification (besoin actif)."""

    permission_classes = ACCES

    def get(self, request, pk):
        besoin = _besoin(request.user, pk)
        data = BesoinSerializer(besoin).data
        reservations = besoin.reservations.select_related(
            "don", "don__donateur", "association", "demande", "besoin")
        data["reservations"] = ReservationSerializer(reservations, many=True).data
        return Response(data)

    def patch(self, request, pk):
        _besoin(request.user, pk)
        serializer = BesoinEcritureSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        _, erreur = _executer(lambda: services.modifier_besoin(pk, request.user, **serializer.validated_data))
        return erreur or Response(BesoinSerializer(_besoin(request.user, pk)).data)


class BesoinStatutView(APIView):
    """POST {statut} : SATISFAIT, ANNULE, ou ACTIF pour rouvrir."""

    permission_classes = ACCES

    def post(self, request, pk):
        _besoin(request.user, pk)
        serializer = ChangementStatutBesoinSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        _, erreur = _executer(
            lambda: services.changer_statut_besoin(pk, serializer.validated_data["statut"], request.user))
        return erreur or Response(BesoinSerializer(_besoin(request.user, pk)).data)


class BesoinDonsCompatiblesView(APIView):
    """GET : dons disponibles de la même catégorie, du meilleur score au moins bon."""

    permission_classes = ACCES

    def get(self, request, pk):
        dons = services.dons_pour_besoin(_besoin(request.user, pk))
        return Response(DonCompatibleSerializer(dons, many=True, context={"request": request}).data)


class BesoinReserverView(APIView):
    """POST {don} : réserver un don pour ce besoin (association vérifiée)."""

    permission_classes = ACCES

    def post(self, request, pk):
        _besoin(request.user, pk)
        serializer = ReservationPourBesoinSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        reservation, erreur = _executer(
            lambda: services.reserver_don(serializer.validated_data["don"], request.user, besoin=pk))
        return erreur or Response(
            {"reservation": reservation.pk, "reservation_statut": reservation.statut, "don": reservation.don_id},
            status=status.HTTP_201_CREATED,
        )
