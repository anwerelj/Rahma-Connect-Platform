from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer

from ..models import Categorie, Notification, ProfilAssociation, ProfilBeneficiaire, ProfilDonateur, Utilisateur
from ..services import ROLES_INSCRIPTION, email_disponible


# ---------------------------------------------------------------------------
# Profils par rôle
# ---------------------------------------------------------------------------

class ProfilDonateurSerializer(serializers.ModelSerializer):
    type_donateur_label = serializers.CharField(source="get_type_donateur_display", read_only=True)

    class Meta:
        model = ProfilDonateur
        fields = ["type_donateur", "type_donateur_label"]


class ProfilAssociationSerializer(serializers.ModelSerializer):
    statut_verification_label = serializers.CharField(source="get_statut_verification_display", read_only=True)

    class Meta:
        model = ProfilAssociation
        fields = [
            "numero_enregistrement", "description",
            "statut_verification", "statut_verification_label", "date_verification",
        ]
        read_only_fields = ["statut_verification", "date_verification"]


class ProfilBeneficiaireSerializer(serializers.ModelSerializer):
    association = serializers.PrimaryKeyRelatedField(read_only=True)

    class Meta:
        model = ProfilBeneficiaire
        fields = ["taille_foyer", "situation", "association"]


PROFIL_SERIALIZERS = {
    Utilisateur.Role.DONATEUR: ("profil_donateur", ProfilDonateurSerializer),
    Utilisateur.Role.ASSOCIATION: ("profil_association", ProfilAssociationSerializer),
    Utilisateur.Role.BENEFICIAIRE: ("profil_beneficiaire", ProfilBeneficiaireSerializer),
}


# ---------------------------------------------------------------------------
# Utilisateur
# ---------------------------------------------------------------------------

class UtilisateurSerializer(serializers.ModelSerializer):
    """Compte + profil de rôle (`profil`, null pour logistique/admin).

    En écriture, `profil` accepte les champs modifiables du rôle
    (ex. {"type_donateur": "restaurant"}). La validation métier est faite par
    services.mettre_a_jour_profil.
    """

    role_label = serializers.CharField(source="get_role_display", read_only=True)
    profil = serializers.DictField(required=False)

    class Meta:
        model = Utilisateur
        fields = [
            "id", "email", "nom", "telephone", "role", "role_label",
            "ville", "adresse", "latitude", "longitude", "langue", "date_joined", "profil",
        ]
        read_only_fields = ["id", "role", "role_label", "date_joined"]

    def validate_email(self, value):
        value = value.strip().lower()
        if not email_disponible(value, sauf=self.instance):
            raise serializers.ValidationError("Cette adresse e-mail est déjà utilisée.")
        return value

    def to_representation(self, instance):
        data = super().to_representation(instance)
        _, ser = PROFIL_SERIALIZERS.get(instance.role, (None, None))
        profil = ser.Meta.model.objects.filter(utilisateur=instance).first() if ser else None
        data["profil"] = ser(profil).data if profil is not None else None
        return data


class InscriptionSerializer(serializers.Serializer):
    nom = serializers.CharField(max_length=100)
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True, style={"input_type": "password"})
    role = serializers.ChoiceField(choices=ROLES_INSCRIPTION)
    telephone = serializers.CharField(max_length=20, required=False, allow_blank=True, default="")
    ville = serializers.CharField(max_length=80, required=False, allow_blank=True, default="")
    latitude = serializers.DecimalField(max_digits=9, decimal_places=6, required=False, allow_null=True,
                                        min_value=-90, max_value=90)
    longitude = serializers.DecimalField(max_digits=9, decimal_places=6, required=False, allow_null=True,
                                         min_value=-180, max_value=180)
    langue = serializers.ChoiceField(choices=Utilisateur.Langue.choices, required=False)
    profil = serializers.DictField(required=False)

    def validate_email(self, value):
        value = value.strip().lower()
        if not email_disponible(value):
            raise serializers.ValidationError("Cette adresse e-mail est déjà utilisée.")
        return value

    def validate(self, attrs):
        candidat = Utilisateur(email=attrs.get("email", ""), nom=attrs.get("nom", ""))
        try:
            validate_password(attrs["password"], candidat)
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"password": list(exc.messages)})
        return attrs


class ChangementMotDePasseSerializer(serializers.Serializer):
    old_password = serializers.CharField(write_only=True)
    new_password = serializers.CharField(write_only=True)

    def validate_new_password(self, value):
        validate_password(value, self.context["request"].user)
        return value


class DemandeReinitialisationSerializer(serializers.Serializer):
    email = serializers.EmailField()


class ConfirmationReinitialisationSerializer(serializers.Serializer):
    uid = serializers.CharField()
    token = serializers.CharField()
    new_password = serializers.CharField(write_only=True)


class CategorieSerializer(serializers.ModelSerializer):
    class Meta:
        model = Categorie
        fields = ["id", "nom", "description"]


class NotificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Notification
        fields = ["id", "titre", "message", "lien", "lue", "date"]


class RahmaTokenObtainPairSerializer(TokenObtainPairSerializer):
    """Connexion JWT par e-mail + mot de passe.

    Ajoute le rôle et le nom dans le jeton (pratique pour l'app mobile) et
    renvoie le profil de l'utilisateur avec les jetons.
    """

    @classmethod
    def get_token(cls, user):
        token = super().get_token(user)
        token["role"] = user.role
        token["nom"] = user.nom
        return token

    def validate(self, attrs):
        attrs[self.username_field] = attrs[self.username_field].strip().lower()
        data = super().validate(attrs)
        data["user"] = UtilisateurSerializer(self.user).data
        return data
