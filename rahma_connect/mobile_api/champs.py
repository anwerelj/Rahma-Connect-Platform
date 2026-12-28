"""Validation des données envoyées par l'application. Les noms de champs sont ceux de l'app."""

from decimal import ROUND_HALF_UP, Decimal

from rest_framework import serializers

from core.models import Categorie, Don

from .traductions import ROLES


class Coordonnee(serializers.FloatField):
    """Le GPS d'un téléphone donne trop de décimales : on arrondit aux 6 décimales de la base."""

    def to_internal_value(self, data):
        return Decimal(str(super().to_internal_value(data))).quantize(Decimal("0.000001"), ROUND_HALF_UP)


def _latitude():
    return Coordonnee(required=False, allow_null=True, min_value=-90, max_value=90)


def _longitude():
    return Coordonnee(required=False, allow_null=True, min_value=-180, max_value=180)


def _categorie():
    return serializers.PrimaryKeyRelatedField(queryset=Categorie.objects.filter(active=True))


class Position(serializers.Serializer):
    latitude = _latitude()
    longitude = _longitude()

    def validate(self, attrs):
        if (attrs.get("latitude") is None) != (attrs.get("longitude") is None):
            raise serializers.ValidationError("Envoyez la latitude et la longitude ensemble.")
        return attrs


class Compte(Position):
    full_name = serializers.CharField(max_length=100)
    phone = serializers.CharField(max_length=20, allow_blank=True, required=False)
    address = serializers.CharField(max_length=200, allow_blank=True, required=False)
    language = serializers.ChoiceField(choices=["fr", "ar"], required=False)


class Inscription(Compte):
    email = serializers.EmailField()
    password = serializers.CharField()
    role = serializers.ChoiceField(choices=[r for r in ROLES.values() if r != "admin"])


class CompteAdmin(Compte):
    email = serializers.EmailField()
    password = serializers.CharField(required=False)


class DonForm(Position):
    title = serializers.CharField(max_length=80)
    category = _categorie()
    description = serializers.CharField(allow_blank=True, required=False)
    quantity = serializers.IntegerField(min_value=1)
    condition = serializers.ChoiceField(choices=Don.Etat.choices)
    address = serializers.CharField(max_length=120, allow_blank=True, required=False)
    expiry_date = serializers.DateField(required=False, allow_null=True)
    photo = serializers.ImageField(required=False)

    def to_internal_value(self, data):
        # Un formulaire (multipart) envoie "" pour une date vide.
        if hasattr(data, "get") and data.get("expiry_date") == "":
            data = data.copy()
            data.pop("expiry_date")
            return {**super().to_internal_value(data), "expiry_date": None}
        return super().to_internal_value(data)


class DemandeForm(serializers.Serializer):
    title = serializers.CharField(max_length=80)
    category = _categorie()
    reason = serializers.CharField()
    quantity = serializers.IntegerField(min_value=1)
    urgency = serializers.IntegerField(min_value=1, max_value=4, default=2)


class BesoinForm(serializers.Serializer):
    title = serializers.CharField(max_length=200)
    category = _categorie()
    quantity = serializers.IntegerField(min_value=1)
    urgency = serializers.IntegerField(min_value=1, max_value=4, default=2)


class StockForm(serializers.Serializer):
    name = serializers.CharField(max_length=80)
    category = _categorie()
    current = serializers.IntegerField(min_value=0, default=0)
    minimum = serializers.IntegerField(min_value=0, default=0)
    maximum = serializers.IntegerField(min_value=0, default=0)


class ReservationForm(serializers.Serializer):
    donation = serializers.IntegerField()
    request = serializers.IntegerField(required=False, allow_null=True)
    need = serializers.IntegerField(required=False, allow_null=True)


class SignalementForm(serializers.Serializer):
    kind = serializers.CharField(required=False, allow_blank=True)
    object_id = serializers.IntegerField(required=False, allow_null=True)
    reason = serializers.CharField(max_length=2000)
