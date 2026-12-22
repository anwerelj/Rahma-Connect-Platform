"""
API mobile — réservations (BF4), missions de livraison (BF6) et scan des QR codes (BF11).

Mêmes règles que le web : toutes les écritures passent par core.services.
"""

from django.db.models import Q
from django.shortcuts import get_object_or_404
from rest_framework import generics, status
from rest_framework.response import Response
from rest_framework.views import APIView

from .. import services
from ..models import Mission, Reservation, Utilisateur
from .serializers_dons import HistoriqueSerializer
from .serializers_logistique import (
    AvancementMissionSerializer,
    CreationMissionSerializer,
    MissionSerializer,
    ReponseReservationSerializer,
    ReservationSerializer,
    ScanSerializer,
    _don_resume,
)
from .views import _refus

R = Utilisateur.Role


def _avec_historique(serializer_class, obj):
    data = serializer_class(obj).data
    data["historique"] = HistoriqueSerializer(services.historique(obj), many=True).data
    return data


# ---------------------------------------------------------------------------
# Réservations (BF4)
# ---------------------------------------------------------------------------

def _reservations_visibles(user):
    """Donateur : réservations faites sur ses dons ; association : les siennes ; admin : toutes."""
    qs = Reservation.objects.select_related("don", "don__donateur", "association", "demande", "besoin")
    if user.is_admin:
        return qs
    if user.role == R.DONATEUR:
        return qs.filter(don__donateur=user)
    if user.role == R.ASSOCIATION:
        return qs.filter(association=user)
    return qs.none()


class ReservationListView(generics.ListAPIView):
    """GET : réservations visibles par l'utilisateur. Paramètre : ?statut=EN_ATTENTE|CONFIRMEE|REFUSEE|ANNULEE"""

    serializer_class = ReservationSerializer

    def get_queryset(self):
        qs = _reservations_visibles(self.request.user)
        statut = self.request.query_params.get("statut", "")
        if statut in Reservation.Statut.values:
            qs = qs.filter(statut=statut)
        return qs


class ReservationDetailView(APIView):
    """GET : détail d'une réservation + historique."""

    def get(self, request, pk):
        reservation = get_object_or_404(_reservations_visibles(request.user), pk=pk)
        return Response(_avec_historique(ReservationSerializer, reservation))


class ReservationReponseView(APIView):
    """POST {statut} : le donateur accepte (CONFIRMEE) ou refuse (REFUSEE) une réservation en attente."""

    def post(self, request, pk):
        get_object_or_404(_reservations_visibles(request.user), pk=pk)
        serializer = ReponseReservationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            services.repondre_reservation(pk, serializer.validated_data["statut"], request.user)
        except services.ActionRefusee as exc:
            return _refus(exc)
        return Response(ReservationSerializer(_reservations_visibles(request.user).get(pk=pk)).data)


# ---------------------------------------------------------------------------
# Missions de livraison (BF6)
# ---------------------------------------------------------------------------

def _missions_visibles(user):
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


class MissionListCreateView(generics.ListAPIView):
    """
    GET  : missions visibles.
           Livreur, paramètre ?onglet= (comme sur le web) :
             dispo     — missions sans livreur (par défaut)
             mes       — mes missions en cours
             terminees — mes missions livrées
           Association / admin : paramètre ?statut= facultatif.
    POST {don} : l'association crée la mission d'un don dont la réservation est confirmée.
    """

    serializer_class = MissionSerializer

    def get_queryset(self):
        user = self.request.user
        qs = _missions_visibles(user)
        if user.role == R.LOGISTIQUE and not user.is_admin:
            onglet = self.request.query_params.get("onglet", "dispo")
            if onglet == "mes":
                return qs.filter(livreur=user).exclude(statut=Mission.Statut.LIVRE)
            if onglet == "terminees":
                return qs.filter(livreur=user, statut=Mission.Statut.LIVRE)
            return qs.filter(livreur__isnull=True)
        statut = self.request.query_params.get("statut", "")
        if statut in Mission.Statut.values:
            qs = qs.filter(statut=statut)
        return qs

    def post(self, request):
        serializer = CreationMissionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            mission = services.creer_mission(serializer.validated_data["don"], request.user)
        except services.Introuvable:
            return Response({"detail": "Don introuvable."}, status=status.HTTP_404_NOT_FOUND)
        except services.ActionRefusee as exc:
            return _refus(exc)
        return Response(MissionSerializer(mission).data, status=status.HTTP_201_CREATED)


class MissionDetailView(APIView):
    """GET : détail d'une mission + historique + étape suivante."""

    def get(self, request, pk):
        mission = get_object_or_404(_missions_visibles(request.user), pk=pk)
        return Response(_avec_historique(MissionSerializer, mission))


class MissionAvancerView(APIView):
    """
    POST {statut} : le livreur fait avancer sa mission d'une étape
      ACCEPTE → EN_ROUTE → RECUPERE → EN_LIVRAISON → LIVRE
    Accepter une mission libre l'assigne au livreur connecté.
    """

    def post(self, request, pk):
        get_object_or_404(_missions_visibles(request.user), pk=pk)
        serializer = AvancementMissionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            services.avancer_mission(pk, serializer.validated_data["statut"], request.user)
        except services.ActionRefusee as exc:
            return _refus(exc)
        mission = Mission.objects.select_related("don", "association", "livreur").get(pk=pk)
        return Response(MissionSerializer(mission).data)


# ---------------------------------------------------------------------------
# Confirmation par QR code (BF11)
# ---------------------------------------------------------------------------

class ScanView(APIView):
    """
    POST {code} : confirme l'étape en cours du don. `code` = contenu du QR code scanné,
    ou référence saisie à la main (RAHMA-DON-2026-0052).
      Livreur                   : collecte  (mission EN_ROUTE → RECUPERE)
      Association, bénéficiaire : livraison (mission EN_LIVRAISON → LIVRE, demande → RECU)
    """

    def post(self, request):
        serializer = ScanSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            resultat = services.confirmer_par_code(serializer.validated_data["code"], request.user)
        except services.Introuvable as exc:
            return Response({"detail": exc.message}, status=status.HTTP_404_NOT_FOUND)
        except services.ActionRefusee as exc:
            return _refus(exc)
        mission, demande = resultat["mission"], resultat["demande"]
        return Response({
            "operation": resultat["operation"],
            "message": resultat["message"],
            "don": _don_resume(resultat["don"]),
            "mission": None if mission is None else {"id": mission.pk, "statut": mission.statut},
            "demande": None if demande is None else {"id": demande.pk, "statut": demande.statut},
        })
