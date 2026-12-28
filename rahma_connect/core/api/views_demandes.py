"""
API mobile — demandes d'aide (BF3).

Mêmes règles que le web : toutes les écritures passent par core.services.
"""

from django.shortcuts import get_object_or_404
from rest_framework import generics, status
from rest_framework.response import Response
from rest_framework.views import APIView

from .. import data as db
from .. import services
from ..models import DemandeAide, Reservation, Utilisateur
from ..services.geo import completer_position
from .serializers_demandes import (
    BeneficiaireSerializer,
    ChangementStatutDemandeSerializer,
    DemandeEcritureSerializer,
    DemandeSerializer,
    ReservationPourDemandeSerializer,
)
from .serializers_dons import DonCompatibleSerializer, HistoriqueSerializer
from .views import _refus

R = Utilisateur.Role
S = DemandeAide.Statut


def _visibles(user):
    return services.demandes_visibles(user).select_related("categorie", "beneficiaire", "association")


class DemandeListCreateView(generics.ListAPIView):
    """
    GET  : bénéficiaire → ses demandes ; association vérifiée → demandes en attente
           (triées par urgence) + celles qu'elle suit. Paramètre : ?statut=
    POST : soumettre une demande (bénéficiaire).
    """

    serializer_class = DemandeSerializer

    def get_queryset(self):
        user = self.request.user
        statut = self.request.query_params.get("statut", "")
        if user.role == R.ASSOCIATION and statut == S.EN_ATTENTE:
            qs = services.demandes_en_attente().select_related("categorie", "beneficiaire", "association")
            return qs if services.association_verifiee(user) else qs.none()
        qs = _visibles(user)
        if statut in db.REQUEST_STATUS:
            qs = qs.filter(statut=statut)
        return qs

    def post(self, request):
        serializer = DemandeEcritureSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            demande = services.soumettre_demande(request.user, **completer_position(serializer.validated_data))
        except services.ActionRefusee as exc:
            return _refus(exc)
        return Response(DemandeSerializer(demande).data, status=status.HTTP_201_CREATED)


class DemandeDetailView(APIView):
    """
    GET   : détail + historique + don réservé (le cas échéant).
    PATCH : modification par le bénéficiaire tant que la demande est en attente.
    """

    def get(self, request, pk):
        demande = get_object_or_404(_visibles(request.user), pk=pk)
        data = DemandeSerializer(demande).data
        data["historique"] = HistoriqueSerializer(services.historique(demande), many=True).data
        reservation = (
            Reservation.objects.filter(demande=demande, statut__in=Reservation.ACTIVES)
            .select_related("don", "don__categorie", "don__donateur").first()
        )
        data["don"] = None
        if reservation is not None:
            data["don"] = {
                "id": reservation.don_id, "titre": reservation.don.titre, "ref": reservation.don.ref,
                "reservation_statut": reservation.statut,
            }
        return Response(data)

    def patch(self, request, pk):
        actuelle = get_object_or_404(_visibles(request.user), pk=pk)
        serializer = DemandeEcritureSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        try:
            data = completer_position(serializer.validated_data, objet=actuelle)
            demande = services.modifier_demande(pk, request.user, **data)
        except services.ActionRefusee as exc:
            return _refus(exc)
        return Response(DemandeSerializer(demande).data)


class DemandeStatutView(APIView):
    """
    POST {statut, motif_refus?}
      VALIDE / REFUSE — association vérifiée (motif_refus obligatoire pour REFUSE)
      ANNULEE         — le bénéficiaire retire une demande en attente
      RECU            — le bénéficiaire confirme la réception
    """

    def post(self, request, pk):
        get_object_or_404(_visibles(request.user), pk=pk)
        serializer = ChangementStatutDemandeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        code = serializer.validated_data["statut"]
        try:
            if code == S.RECU:
                services.confirmer_reception_demande(pk, request.user)
            elif code == S.ANNULEE:
                services.annuler_demande(pk, request.user)
            else:
                services.traiter_demande(pk, code, request.user, serializer.validated_data["motif_refus"])
        except services.ActionRefusee as exc:
            return _refus(exc)
        return Response(DemandeSerializer(_visibles(request.user).get(pk=pk)).data)


class DemandeDonsCompatiblesView(APIView):
    """GET : dons disponibles de la même catégorie, du meilleur score au moins bon (association)."""

    def get(self, request, pk):
        if not request.user.has_role(R.ASSOCIATION):
            return _refus(services.PermissionRefusee())
        demande = get_object_or_404(_visibles(request.user), pk=pk)
        dons = services.dons_compatibles(demande)
        return Response(DonCompatibleSerializer(dons, many=True, context={"request": request}).data)


class DemandeReserverView(APIView):
    """POST {don} : réserver un don pour cette demande validée (association qui la suit)."""

    def post(self, request, pk):
        demande = get_object_or_404(_visibles(request.user), pk=pk)
        serializer = ReservationPourDemandeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            reservation = services.reserver_don(serializer.validated_data["don"], request.user, demande=demande)
        except services.Introuvable:
            return Response({"detail": "Don introuvable."}, status=status.HTTP_404_NOT_FOUND)
        except services.ActionRefusee as exc:
            return _refus(exc)
        return Response(
            {"reservation": reservation.pk, "reservation_statut": reservation.statut, "don": reservation.don_id},
            status=status.HTTP_201_CREATED,
        )


class BeneficiaireListView(generics.ListAPIView):
    """Personnes accompagnées par l'association connectée. Paramètre : ?q= (nom, ville, téléphone)."""

    serializer_class = BeneficiaireSerializer

    def list(self, request, *args, **kwargs):
        if not request.user.has_role(R.ASSOCIATION):
            return _refus(services.PermissionRefusee())
        return super().list(request, *args, **kwargs)

    def get_queryset(self):
        return services.beneficiaires_suivis(self.request.user, self.request.query_params.get("q", ""))


class BeneficiaireDetailView(APIView):
    """Fiche d'une personne accompagnée + `demandes` traitées par l'association."""

    def get(self, request, pk):
        if not request.user.has_role(R.ASSOCIATION):
            return _refus(services.PermissionRefusee())
        beneficiaire = get_object_or_404(services.beneficiaires_suivis(request.user), pk=pk)
        data = BeneficiaireSerializer(beneficiaire).data
        data["demandes"] = DemandeSerializer(
            services.demandes_du_beneficiaire(request.user, beneficiaire), many=True).data
        return Response(data)
