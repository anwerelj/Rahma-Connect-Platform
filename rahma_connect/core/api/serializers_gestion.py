"""Sérialiseurs de l'API mobile : stock (BF5), signalements et administration (BF8)."""

from rest_framework import serializers

from ..models import Categorie, MouvementStock, ProfilAssociation, Signalement, Stock


# ---------------------------------------------------------------------------
# Stock
# ---------------------------------------------------------------------------

class StockSerializer(serializers.ModelSerializer):
    categorie_nom = serializers.CharField(source="categorie.nom", read_only=True)
    est_faible = serializers.BooleanField(read_only=True)

    class Meta:
        model = Stock
        fields = ["id", "nom", "categorie", "categorie_nom", "quantite_actuelle", "stock_min", "stock_max", "est_faible"]
        read_only_fields = ["id", "categorie_nom", "est_faible"]

    def validate_categorie(self, value):
        if not value.active:
            raise serializers.ValidationError("Cette catégorie n'est plus active.")
        return value


class SeuilsStockSerializer(serializers.Serializer):
    stock_min = serializers.IntegerField(min_value=0, required=False)
    stock_max = serializers.IntegerField(min_value=0, required=False)


class MouvementStockEcritureSerializer(serializers.Serializer):
    type = serializers.ChoiceField(choices=MouvementStock.Type.choices)
    quantite = serializers.IntegerField()


class MouvementStockSerializer(serializers.ModelSerializer):
    stock_nom = serializers.CharField(source="stock.nom", read_only=True)
    type_label = serializers.CharField(source="get_type_display", read_only=True)
    don_ref = serializers.CharField(source="don.ref", read_only=True, default=None)
    auteur_nom = serializers.CharField(source="auteur.nom", read_only=True, default=None)

    class Meta:
        model = MouvementStock
        fields = ["id", "stock", "stock_nom", "type", "type_label", "quantite", "don", "don_ref", "auteur_nom", "date"]
        read_only_fields = fields


# ---------------------------------------------------------------------------
# Signalements
# ---------------------------------------------------------------------------

class SignalementSerializer(serializers.ModelSerializer):
    statut_label = serializers.CharField(source="get_statut_display", read_only=True)
    auteur_nom = serializers.CharField(source="auteur.nom", read_only=True)

    class Meta:
        model = Signalement
        fields = ["id", "motif", "description", "don", "demande", "statut", "statut_label", "auteur_nom", "date"]
        read_only_fields = fields


class SignalementEcritureSerializer(serializers.Serializer):
    motif = serializers.CharField(max_length=120)
    description = serializers.CharField(required=False, allow_blank=True, default="")
    don = serializers.IntegerField(required=False, allow_null=True)
    demande = serializers.IntegerField(required=False, allow_null=True)


class TraitementSignalementSerializer(serializers.Serializer):
    statut = serializers.ChoiceField(choices=[Signalement.Statut.EN_COURS, Signalement.Statut.TRAITE])


# ---------------------------------------------------------------------------
# Administration
# ---------------------------------------------------------------------------

class CategorieAdminSerializer(serializers.ModelSerializer):
    class Meta:
        model = Categorie
        fields = ["id", "nom", "description", "active"]
        read_only_fields = ["id", "active"]
        extra_kwargs = {"nom": {"validators": []}}  # le doublon est vérifié par le service


class VerificationAssociationSerializer(serializers.Serializer):
    statut = serializers.ChoiceField(
        choices=[ProfilAssociation.Verification.VERIFIEE, ProfilAssociation.Verification.REFUSEE],
    )
