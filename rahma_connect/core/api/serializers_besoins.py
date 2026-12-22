"""Sérialiseurs de l'API mobile pour les besoins des associations (BF4)."""

from rest_framework import serializers

from ..models import Besoin, Categorie, Priorite


class BesoinSerializer(serializers.ModelSerializer):
    """Lecture d'un besoin issu de services.besoins_visibles (quantités de couverture comprises)."""

    categorie_nom = serializers.CharField(source="categorie.nom", read_only=True)
    statut_label = serializers.CharField(source="get_statut_display", read_only=True)
    priorite_label = serializers.CharField(source="get_priorite_display", read_only=True)
    association = serializers.SerializerMethodField()
    quantite_reservee = serializers.IntegerField(read_only=True)
    quantite_recue = serializers.IntegerField(read_only=True)
    quantite_restante = serializers.IntegerField(read_only=True)

    class Meta:
        model = Besoin
        fields = [
            "id", "description", "categorie", "categorie_nom", "quantite",
            "quantite_reservee", "quantite_recue", "quantite_restante",
            "priorite", "priorite_label", "localisation", "statut", "statut_label",
            "association", "date_creation",
        ]
        read_only_fields = fields

    def get_association(self, besoin):
        if besoin.association is None:
            return None
        return {"id": besoin.association_id, "nom": besoin.association.nom}


class BesoinEcritureSerializer(serializers.Serializer):
    """Déclaration (POST) et modification (PATCH, partiel)."""

    description = serializers.CharField(max_length=200)
    categorie = serializers.PrimaryKeyRelatedField(queryset=Categorie.objects.filter(active=True))
    quantite = serializers.IntegerField(min_value=1)
    priorite = serializers.ChoiceField(choices=Priorite.choices, default=Priorite.MOYENNE)
    localisation = serializers.CharField(max_length=120)


class ChangementStatutBesoinSerializer(serializers.Serializer):
    statut = serializers.ChoiceField(choices=Besoin.Statut.choices)


class ReservationPourBesoinSerializer(serializers.Serializer):
    don = serializers.IntegerField()
