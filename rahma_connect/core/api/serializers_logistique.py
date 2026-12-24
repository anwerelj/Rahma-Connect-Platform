"""Sérialiseurs de l'API mobile pour les réservations (BF4) et les missions de livraison (BF6)."""

from rest_framework import serializers

from ..models import Mission, Reservation
from ..services import ETAPE_SUIVANTE


def _don_resume(don):
    return {
        "id": don.id, "ref": don.ref, "titre": don.titre, "quantite": don.quantite,
        "statut": don.statut, "statut_label": don.get_statut_display(),
        "localisation": don.localisation,
    }


def _personne(user):
    return None if user is None else {"id": user.id, "nom": user.nom}


class ReservationSerializer(serializers.ModelSerializer):
    statut_label = serializers.CharField(source="get_statut_display", read_only=True)
    don = serializers.SerializerMethodField()
    donateur = serializers.SerializerMethodField()
    association = serializers.SerializerMethodField()
    demande = serializers.SerializerMethodField()
    besoin = serializers.SerializerMethodField()

    class Meta:
        model = Reservation
        fields = [
            "id", "statut", "statut_label", "quantite", "don", "donateur", "association",
            "demande", "besoin", "date_creation", "date_reponse",
        ]
        read_only_fields = fields

    def get_don(self, reservation):
        return _don_resume(reservation.don)

    def get_donateur(self, reservation):
        return _personne(reservation.don.donateur)

    def get_association(self, reservation):
        return _personne(reservation.association)

    def get_demande(self, reservation):
        demande = reservation.demande
        return None if demande is None else {"id": demande.id, "titre": demande.titre}

    def get_besoin(self, reservation):
        besoin = reservation.besoin
        return None if besoin is None else {"id": besoin.id, "description": besoin.description}


class ReponseReservationSerializer(serializers.Serializer):
    statut = serializers.ChoiceField(choices=[Reservation.Statut.CONFIRMEE, Reservation.Statut.REFUSEE])


class MissionSerializer(serializers.ModelSerializer):
    statut_label = serializers.CharField(source="get_statut_display", read_only=True)
    don = serializers.SerializerMethodField()
    association = serializers.SerializerMethodField()
    livreur = serializers.SerializerMethodField()
    etape_suivante = serializers.SerializerMethodField()
    distance_livreur_km = serializers.SerializerMethodField()

    class Meta:
        model = Mission
        fields = [
            "id", "statut", "statut_label", "don", "association", "livreur",
            "point_collecte", "point_livraison", "distance_km", "distance_livreur_km",
            "date_creation", "date_livraison", "etape_suivante",
        ]
        read_only_fields = fields

    def get_don(self, mission):
        return _don_resume(mission.don)

    def get_association(self, mission):
        return _personne(mission.association)

    def get_livreur(self, mission):
        return _personne(mission.livreur)

    def get_distance_livreur_km(self, mission):
        """Du livreur connecté au point de collecte (voir services.avec_distance_livreur)."""
        return getattr(mission, "distance_livreur_km", None)

    def get_etape_suivante(self, mission):
        """Prochaine action possible pour le livreur : {statut, libelle} ou null si livrée."""
        etape = ETAPE_SUIVANTE.get(mission.statut)
        return None if etape is None else {"statut": etape[0], "libelle": etape[1]}


class CreationMissionSerializer(serializers.Serializer):
    don = serializers.IntegerField()


class ScanSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=500)


class AvancementMissionSerializer(serializers.Serializer):
    statut = serializers.ChoiceField(choices=[code for code, _ in ETAPE_SUIVANTE.values()])
