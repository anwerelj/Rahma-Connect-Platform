"""Sérialiseurs de l'API mobile pour les dons (BF2)."""

from django.utils import timezone
from rest_framework import serializers

from .. import data as db
from ..models import Categorie, Don, HistoriqueStatut
from ..services.geo import distance_entre


class DonSerializer(serializers.ModelSerializer):
    """Lecture d'un don. `photo` est une URL absolue (ou null)."""

    categorie_nom = serializers.CharField(source="categorie.nom", read_only=True)
    etat_label = serializers.CharField(source="get_etat_display", read_only=True)
    statut_label = serializers.CharField(source="get_statut_display", read_only=True)
    donateur = serializers.SerializerMethodField()
    est_expire = serializers.BooleanField(read_only=True)
    distance_km = serializers.SerializerMethodField()

    class Meta:
        model = Don
        fields = [
            "id", "ref", "titre", "categorie", "categorie_nom", "description", "quantite",
            "etat", "etat_label", "localisation", "latitude", "longitude", "photo",
            "statut", "statut_label", "donateur", "date_publication", "date_limite",
            "est_expire", "distance_km",
        ]
        read_only_fields = fields

    def get_donateur(self, don):
        return {"id": don.donateur_id, "nom": don.donateur.nom}

    def get_distance_km(self, don):
        if hasattr(don, "distance_km"):
            return don.distance_km
        request = self.context.get("request")
        return distance_entre(request.user, don) if request else None


class DonCompatibleSerializer(DonSerializer):
    """Don proposé pour une demande, avec son score sur 100 et le détail des critères (§8.2)."""

    score = serializers.IntegerField(read_only=True)
    criteres = serializers.ListField(child=serializers.DictField(), read_only=True)

    class Meta(DonSerializer.Meta):
        fields = DonSerializer.Meta.fields + ["score", "criteres"]
        read_only_fields = fields


class HistoriqueSerializer(serializers.ModelSerializer):
    acteur = serializers.CharField(source="acteur.nom", default=None, read_only=True)

    class Meta:
        model = HistoriqueStatut
        fields = ["date", "ancien_statut", "nouveau_statut", "acteur", "commentaire"]


class DonEcritureSerializer(serializers.Serializer):
    """Publication (POST, multipart ou JSON) et modification (PATCH) d'un don."""

    titre = serializers.CharField(max_length=80)
    categorie = serializers.PrimaryKeyRelatedField(queryset=Categorie.objects.filter(active=True))
    description = serializers.CharField()
    quantite = serializers.IntegerField(min_value=1)
    etat = serializers.ChoiceField(choices=Don.Etat.choices)
    localisation = serializers.CharField(max_length=120)
    date_limite = serializers.DateField(required=False, allow_null=True)
    latitude = serializers.DecimalField(max_digits=9, decimal_places=6, required=False, allow_null=True,
                                        min_value=-90, max_value=90)
    longitude = serializers.DecimalField(max_digits=9, decimal_places=6, required=False, allow_null=True,
                                         min_value=-180, max_value=180)
    # Contrôle complet (taille, format, EXIF) dans services.photos.
    photo = serializers.ImageField(required=False, allow_null=True)
    supprimer_photo = serializers.BooleanField(required=False, default=False)

    def validate_date_limite(self, value):
        if value and value < timezone.localdate():
            raise serializers.ValidationError("La date limite ne peut pas être dans le passé.")
        return value


class ChangementStatutDonSerializer(serializers.Serializer):
    statut = serializers.ChoiceField(choices=list(db.DONATION_STATUS))
