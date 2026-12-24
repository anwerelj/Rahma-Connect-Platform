"""
API mobile — dons (BF2).

Mêmes règles que le web : toutes les écritures passent par core.services.
"""

from django.db.models import Q
from django.shortcuts import get_object_or_404
from rest_framework import generics, status
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from .. import data as db
from .. import services
from ..models import Don, Utilisateur
from ..services.geo import completer_position, distance_entre
from .serializers_dons import (
    ChangementStatutDonSerializer,
    DonEcritureSerializer,
    DonSerializer,
    HistoriqueSerializer,
)
from .views import _refus

R = Utilisateur.Role


def _avec_distance(dons, user):
    dons = list(dons)
    for d in dons:
        d.distance_km = distance_entre(user, d)
    return dons


class DonListCreateView(generics.ListAPIView):
    """
    GET  : dons disponibles (non expirés) — associations et administrateurs.
           Paramètres : ?q=texte, ?categorie=<id>, ?tri=recent|distance
    POST : publier un don (donateur). multipart/form-data pour envoyer une photo.
    """

    serializer_class = DonSerializer
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def list(self, request, *args, **kwargs):
        if not request.user.has_role(R.ASSOCIATION):
            return _refus(services.PermissionRefusee())
        return super().list(request, *args, **kwargs)

    def get_queryset(self):
        dons = services.dons_disponibles().select_related("categorie", "donateur")
        params = self.request.query_params
        cat = params.get("categorie", "")
        q = params.get("q", "").strip()
        if cat.isdigit():
            dons = dons.filter(categorie_id=int(cat))
        if q:
            dons = dons.filter(Q(titre__icontains=q) | Q(description__icontains=q))
        dons = _avec_distance(dons, self.request.user)
        if params.get("tri") == "distance":
            dons.sort(key=lambda d: (d.distance_km is None, d.distance_km or 0))
        return dons

    def post(self, request):
        serializer = DonEcritureSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = completer_position(serializer.validated_data)
        data.pop("supprimer_photo", None)
        try:
            don = services.publier_don(request.user, **data)
        except services.ActionRefusee as exc:
            return _refus(exc)
        return Response(DonSerializer(don, context={"request": request}).data, status=status.HTTP_201_CREATED)


class DonDetailView(APIView):
    """
    GET   : détail + historique (un donateur ne voit que ses dons).
    PATCH : modification par le donateur tant que le don est disponible.
            Champs partiels ; `photo` pour remplacer, `supprimer_photo=true` pour retirer.
    """

    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def _don(self, request, pk):
        return get_object_or_404(services.dons_visibles(request.user).select_related("categorie", "donateur"), pk=pk)

    def get(self, request, pk):
        don = self._don(request, pk)
        data = DonSerializer(don, context={"request": request}).data
        data["historique"] = HistoriqueSerializer(services.historique(don), many=True).data
        return Response(data)

    def patch(self, request, pk):
        don = self._don(request, pk)
        serializer = DonEcritureSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        data = completer_position(serializer.validated_data, objet=don)
        try:
            don = services.modifier_don(
                don.pk, request.user,
                photo=data.pop("photo", None), supprimer_photo=data.pop("supprimer_photo", False),
                **data,
            )
        except services.ActionRefusee as exc:
            return _refus(exc)
        return Response(DonSerializer(don, context={"request": request}).data)


class DonStatutView(APIView):
    """
    POST {statut} : faire avancer un don, avec les mêmes règles que le web.
      RESERVE    — association vérifiée réserve le don
      COLLECTE   — le donateur confirme la remise
      RECU       — l'association confirme la réception
      DISTRIBUE  — l'association a distribué le don
      ANNULE     — le donateur annule un don disponible
    """

    def post(self, request, pk):
        get_object_or_404(services.dons_visibles(request.user), pk=pk)
        serializer = ChangementStatutDonSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        code = serializer.validated_data["statut"]
        try:
            if code == Don.Statut.RESERVE:
                services.reserver_don(pk, request.user)
            else:
                services.changer_statut_don(pk, code, request.user)
        except services.ActionRefusee as exc:
            return _refus(exc)
        don = Don.objects.select_related("categorie", "donateur").get(pk=pk)
        return Response(DonSerializer(don, context={"request": request}).data)


class MesDonsView(generics.ListAPIView):
    """GET : dons du donateur connecté. Paramètre : ?statut=DISPONIBLE|RESERVE|..."""

    serializer_class = DonSerializer

    def list(self, request, *args, **kwargs):
        if request.user.role != R.DONATEUR:
            return _refus(services.PermissionRefusee())
        return super().list(request, *args, **kwargs)

    def get_queryset(self):
        dons = Don.objects.filter(donateur=self.request.user).select_related("categorie", "donateur")
        statut = self.request.query_params.get("statut", "")
        if statut in db.DONATION_STATUS:
            dons = dons.filter(statut=statut)
        return dons
