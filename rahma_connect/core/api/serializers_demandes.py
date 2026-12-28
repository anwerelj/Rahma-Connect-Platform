"""Sérialiseurs de l'API mobile pour les demandes d'aide (BF3)."""

from rest_framework import serializers

from ..models import Categorie, DemandeAide, Priorite, Utilisateur


class DemandeSerializer(serializers.ModelSerializer):
    categorie_nom = serializers.CharField(source="categorie.nom", read_only=True)
    statut_label = serializers.CharField(source="get_statut_display", read_only=True)
    priorite_label = serializers.CharField(source="get_priorite_display", read_only=True)
    beneficiaire = serializers.SerializerMethodField()
    association = serializers.SerializerMethodField()

    class Meta:
        model = DemandeAide
        fields = [
            "id", "titre", "categorie", "categorie_nom", "description", "quantite", "motif",
            "priorite", "priorite_label", "localisation", "latitude", "longitude",
            "statut", "statut_label", "beneficiaire", "association",
            "date_creation", "date_traitement", "motif_refus",
        ]
        read_only_fields = fields

    def get_beneficiaire(self, demande):
        return {"id": demande.beneficiaire_id, "nom": demande.beneficiaire.nom}

    def get_association(self, demande):
        if demande.association_id is None:
            return None
        return {"id": demande.association_id, "nom": demande.association.nom}


class BeneficiaireSerializer(serializers.ModelSerializer):
    """Personne accompagnée par l'association (voir services.beneficiaires_suivis)."""

    nb_demandes = serializers.IntegerField(read_only=True)
    nb_en_cours = serializers.IntegerField(read_only=True)
    nb_recues = serializers.IntegerField(read_only=True)
    derniere_demande = serializers.DateTimeField(read_only=True)

    class Meta:
        model = Utilisateur
        fields = ["id", "nom", "telephone", "ville", "adresse",
                  "nb_demandes", "nb_en_cours", "nb_recues", "derniere_demande"]
        read_only_fields = fields


class DemandeEcritureSerializer(serializers.Serializer):
    """Soumission (POST) et modification (PATCH, partiel) par le bénéficiaire."""

    titre = serializers.CharField(max_length=80)
    categorie = serializers.PrimaryKeyRelatedField(queryset=Categorie.objects.filter(active=True))
    description = serializers.CharField()
    quantite = serializers.IntegerField(min_value=1)
    motif = serializers.CharField(max_length=200)
    priorite = serializers.ChoiceField(choices=Priorite.choices, default=Priorite.MOYENNE)
    localisation = serializers.CharField(max_length=120)
    latitude = serializers.DecimalField(max_digits=9, decimal_places=6, required=False, allow_null=True,
                                        min_value=-90, max_value=90)
    longitude = serializers.DecimalField(max_digits=9, decimal_places=6, required=False, allow_null=True,
                                         min_value=-180, max_value=180)


class ChangementStatutDemandeSerializer(serializers.Serializer):
    statut = serializers.ChoiceField(choices=["VALIDE", "REFUSE", "ANNULEE", "RECU"])
    motif_refus = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")


class ReservationPourDemandeSerializer(serializers.Serializer):
    don = serializers.IntegerField()
