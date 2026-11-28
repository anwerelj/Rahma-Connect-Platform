"""
API REST pour l'application mobile (React Native).

Authentification : JWT (Authorization: Bearer <access>).
Les vues de l'API ne contiennent pas de logique métier : elles appellent
core.services, comme les vues web.
"""

from rest_framework import generics, permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView

from .. import data as db
from .serializers import CategorieSerializer, RahmaTokenObtainPairSerializer, UtilisateurSerializer


class LoginView(TokenObtainPairView):
    """POST {email, password} → {access, refresh, user}"""
    serializer_class = RahmaTokenObtainPairSerializer


class LogoutView(APIView):
    """POST {refresh} → révoque le refresh token (blacklist)."""

    def post(self, request):
        try:
            RefreshToken(request.data.get("refresh", "")).blacklist()
        except TokenError:
            return Response({"detail": "Jeton invalide ou déjà révoqué."}, status=status.HTTP_400_BAD_REQUEST)
        return Response(status=status.HTTP_205_RESET_CONTENT)


class MeView(generics.RetrieveUpdateAPIView):
    """GET / PATCH du profil de l'utilisateur connecté."""
    serializer_class = UtilisateurSerializer

    def get_object(self):
        return self.request.user


class CategorieListView(generics.ListAPIView):
    """Catégories actives (lecture publique)."""
    serializer_class = CategorieSerializer
    permission_classes = [permissions.AllowAny]
    pagination_class = None

    def get_queryset(self):
        return db.categories_actives()
