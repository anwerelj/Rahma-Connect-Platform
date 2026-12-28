"""Briques communes aux vues : erreurs, droits, pagination."""

from django.core.exceptions import ValidationError as DjangoValidationError
from django.http import Http404
from rest_framework import status
from rest_framework.exceptions import APIException, PermissionDenied, ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.views import APIView

from core import services


class Refus(APIException):
    status_code = status.HTTP_400_BAD_REQUEST


class Vue(APIView):
    """Traduit les refus de la couche services en réponses HTTP lisibles par l'app."""

    roles = ()  # rôles autorisés ; vide = tout utilisateur connecté

    def check_permissions(self, request):
        super().check_permissions(request)
        if self.roles and request.user.role not in self.roles:
            raise PermissionDenied(services.PermissionRefusee().message)

    def handle_exception(self, exc):
        if isinstance(exc, services.Introuvable):
            exc = Http404()
        elif isinstance(exc, services.PermissionRefusee):
            exc = PermissionDenied(exc.message)
        elif isinstance(exc, services.ActionRefusee):
            exc = Refus(exc.message)
        elif isinstance(exc, DjangoValidationError):  # mot de passe trop faible
            exc = ValidationError({"password": list(exc.messages)})
        return super().handle_exception(exc)


class Pages(PageNumberPagination):
    page_size = 50


def paginer(vue, request, objets, mettre_en_forme):
    pages = Pages()
    page = pages.paginate_queryset(objets, request, view=vue)
    return pages.get_paginated_response([mettre_en_forme(o) for o in page])


def valider(formulaire, request, partiel=False):
    f = formulaire(data=request.data, partial=partiel)
    f.is_valid(raise_exception=True)
    return dict(f.validated_data)


def filtrer_statut(qs, request, table, champ="statut"):
    """?status= avec un code mobile ; un code inconnu ne renvoie rien."""
    from .traductions import vers_base

    code = request.query_params.get("status")
    return qs.filter(**{f"{champ}__in": vers_base(table, code)}) if code else qs


def recherche(request):
    return request.query_params.get("q", "").strip()


def ok():
    return Response({"detail": "ok"})
