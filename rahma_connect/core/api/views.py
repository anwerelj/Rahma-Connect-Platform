"""
API REST pour l'application mobile (React Native).

Authentification : JWT (Authorization: Bearer <access>).
Les vues de l'API ne contiennent pas de logique métier : elles appellent
core.services, comme les vues web.
"""

from django.core.exceptions import ValidationError as DjangoValidationError
from django.urls import reverse
from django.utils.translation import get_language
from rest_framework import generics, permissions, status
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView

from .. import data as db
from .. import services
from ..services.geo import completer_position
from .serializers import (
    CategorieSerializer,
    ChangementMotDePasseSerializer,
    ConfirmationReinitialisationSerializer,
    DemandeReinitialisationSerializer,
    InscriptionSerializer,
    NotificationSerializer,
    RahmaTokenObtainPairSerializer,
    UtilisateurSerializer,
)


def _jetons(user):
    refresh = RahmaTokenObtainPairSerializer.get_token(user)
    return {"access": str(refresh.access_token), "refresh": str(refresh)}


def _refus(exc):
    code = status.HTTP_403_FORBIDDEN if isinstance(exc, services.PermissionRefusee) else status.HTTP_400_BAD_REQUEST
    return Response({"detail": exc.message}, status=code)


class LoginView(TokenObtainPairView):
    """POST {email, password} → {access, refresh, user}"""
    serializer_class = RahmaTokenObtainPairSerializer
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"


class RegisterView(APIView):
    """POST {nom, email, password, role, telephone?, ville?, latitude?, longitude?, langue?, profil?} → 201 {access, refresh, user}"""
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"

    def post(self, request):
        serializer = InscriptionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            donnees = completer_position(serializer.validated_data, "ville")
            user = services.inscrire_utilisateur(**{"langue": get_language(), **donnees})
        except services.ActionRefusee as exc:
            return _refus(exc)
        return Response(
            {**_jetons(user), "user": UtilisateurSerializer(user).data},
            status=status.HTTP_201_CREATED,
        )


class LogoutView(APIView):
    """POST {refresh} → révoque le refresh token (blacklist)."""

    def post(self, request):
        try:
            RefreshToken(request.data.get("refresh", "")).blacklist()
        except TokenError:
            return Response({"detail": "Jeton invalide ou déjà révoqué."}, status=status.HTTP_400_BAD_REQUEST)
        return Response(status=status.HTTP_205_RESET_CONTENT)


class MeView(generics.RetrieveUpdateAPIView):
    """GET / PATCH du compte et du profil de rôle de l'utilisateur connecté."""
    serializer_class = UtilisateurSerializer
    http_method_names = ["get", "patch", "head", "options"]

    def get_object(self):
        return self.request.user

    def perform_update(self, serializer):
        # Passe par la couche services (mêmes règles que la page web "Mon profil").
        user = self.request.user
        services.mettre_a_jour_profil(user, **completer_position(serializer.validated_data, "ville", user))

    def update(self, request, *args, **kwargs):
        try:
            super().update(request, *args, **kwargs)
        except services.ActionRefusee as exc:
            return _refus(exc)
        request.user.refresh_from_db()
        return Response(UtilisateurSerializer(request.user).data)


class PasswordChangeView(APIView):
    """POST {old_password, new_password} → {access, refresh}

    Toutes les sessions mobiles existantes sont révoquées ; de nouveaux jetons
    sont renvoyés pour l'appareil courant.
    """
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"

    def post(self, request):
        serializer = ChangementMotDePasseSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        try:
            services.changer_mot_de_passe(
                request.user, serializer.validated_data["old_password"], serializer.validated_data["new_password"],
            )
        except services.ActionRefusee as exc:
            return _refus(exc)
        return Response(_jetons(request.user))


class PasswordResetRequestView(APIView):
    """POST {email} → 200 dans tous les cas (n'indique pas si le compte existe).

    L'e-mail contient un lien vers la page web de réinitialisation ; l'app
    mobile peut aussi extraire uid/token du lien et appeler /password/reset/confirm/.
    """
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "password_reset"

    def post(self, request):
        serializer = DemandeReinitialisationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        services.demander_reinitialisation(
            serializer.validated_data["email"],
            lambda uid, token: request.build_absolute_uri(reverse("reinitialiser_mot_de_passe", args=[uid, token])),
        )
        return Response({
            "detail": "Si un compte actif correspond à cette adresse, un e-mail de réinitialisation a été envoyé.",
        })


class PasswordResetConfirmView(APIView):
    """POST {uid, token, new_password} → 200"""
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "password_reset"

    def post(self, request):
        serializer = ConfirmationReinitialisationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        user = services.utilisateur_du_lien(data["uid"], data["token"])
        if user is None:
            return Response({"detail": "Ce lien de réinitialisation est invalide ou a expiré."}, status=400)
        try:
            services.reinitialiser_mot_de_passe(data["uid"], data["token"], data["new_password"])
        except DjangoValidationError as exc:  # mot de passe trop faible
            return Response({"new_password": list(exc.messages)}, status=400)
        except services.ActionRefusee as exc:
            return _refus(exc)
        return Response({"detail": "Mot de passe modifié. Vous pouvez vous connecter."})


class CategorieListView(generics.ListAPIView):
    """Catégories actives (lecture publique)."""
    serializer_class = CategorieSerializer
    permission_classes = [permissions.AllowAny]
    pagination_class = None

    def get_queryset(self):
        return db.categories_actives()


class NotificationListView(generics.ListAPIView):
    """Notifications de l'utilisateur connecté, utilisables par le mobile."""
    serializer_class = NotificationSerializer

    def get_queryset(self):
        queryset = self.request.user.notifications.all()
        unread = self.request.query_params.get("unread")
        if unread in ("1", "true"):
            queryset = queryset.filter(lue=False)
        return queryset


class NotificationReadView(APIView):
    """Marque une notification comme lue."""

    def post(self, request, pk):
        notification = request.user.notifications.filter(pk=pk).first()
        if notification is None:
            return Response({"detail": "Notification introuvable."}, status=404)
        notification.lue = True
        notification.save(update_fields=["lue"])
        return Response(NotificationSerializer(notification).data)


class NotificationsReadAllView(APIView):
    """Marque toutes les notifications de l'utilisateur comme lues."""

    def post(self, request):
        updated = request.user.notifications.filter(lue=False).update(lue=True)
        return Response({"updated": updated})


class TableauDeBordView(APIView):
    """GET : indicateurs et graphiques du tableau de bord de l'utilisateur connecté (BF10)."""

    def get(self, request):
        return Response(services.tableau_de_bord(request.user))


class ImpactView(APIView):
    """GET : impact social de la plateforme (BF13), chiffres agrégés."""

    def get(self, request):
        chiffres = services.impact()
        return Response({
            **chiffres,
            "indicateurs": services.indicateurs_impact(chiffres),
            "graphique": services.graphique_impact(chiffres),
        })
