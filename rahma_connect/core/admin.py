"""Interface /django-admin/ (outil technique pour l'équipe, pas pour les utilisateurs)."""

from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from . import models


@admin.register(models.Utilisateur)
class UtilisateurAdmin(UserAdmin):
    ordering = ["nom"]
    list_display = ["email", "nom", "role", "ville", "is_active", "date_joined"]
    list_filter = ["role", "is_active", "is_staff"]
    search_fields = ["email", "nom"]
    fieldsets = [
        (None, {"fields": ["email", "password"]}),
        ("Informations", {"fields": ["nom", "telephone", "role", "langue", "ville", "adresse", "latitude", "longitude"]}),
        ("Droits", {"fields": ["is_active", "is_staff", "is_superuser", "groups", "user_permissions"]}),
        ("Dates", {"fields": ["last_login", "date_joined"]}),
    ]
    add_fieldsets = [
        (None, {"classes": ["wide"], "fields": ["email", "nom", "role", "password1", "password2"]}),
    ]


for model in [
    models.ProfilDonateur, models.ProfilAssociation, models.ProfilBeneficiaire,
    models.Categorie, models.Don, models.DemandeAide, models.Besoin, models.Reservation,
    models.Stock, models.MouvementStock, models.Mission, models.HistoriqueStatut,
    models.Notification, models.Signalement,
]:
    admin.site.register(model)
