from rest_framework import serializers
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer

from ..models import Categorie, Utilisateur


class UtilisateurSerializer(serializers.ModelSerializer):
    role_label = serializers.CharField(source="get_role_display", read_only=True)

    class Meta:
        model = Utilisateur
        fields = [
            "id", "email", "nom", "telephone", "role", "role_label",
            "ville", "adresse", "latitude", "longitude", "date_joined",
        ]
        read_only_fields = ["id", "email", "role", "role_label", "date_joined"]


class CategorieSerializer(serializers.ModelSerializer):
    class Meta:
        model = Categorie
        fields = ["id", "nom", "description"]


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
