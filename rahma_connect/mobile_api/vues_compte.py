"""Connexion, inscription, profil, notifications."""

from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from core import services
from core.api.serializers import RahmaTokenObtainPairSerializer
from core.api.views import LoginView, _jetons
from core.services.geo import coordonnees_ville

from . import format as f
from .champs import Compte, Inscription
from .outils import Refus, Vue, ok, paginer, valider
from .traductions import ROLES, vers_base


def champs_compte(data, user=None):
    """Champs de la base à partir de ceux de l'app. La position vient du GPS, sinon de la ville citée."""
    noms = {"full_name": "nom", "phone": "telephone", "language": "langue", "email": "email"}
    champs = {fr: data[en] for en, fr in noms.items() if en in data}
    adresse = data.get("address")
    if adresse is not None and (user is None or adresse != (user.adresse or user.ville)):
        champs["adresse"] = adresse
        champs["ville"] = adresse.split(",")[-1].strip()[:80]
    if data.get("latitude") is not None:
        champs["latitude"], champs["longitude"] = data["latitude"], data["longitude"]
    elif "adresse" in champs:
        position = coordonnees_ville(champs["adresse"])
        if position:
            champs["latitude"], champs["longitude"] = position
    return champs


class ConnexionSerializer(RahmaTokenObtainPairSerializer):
    def validate(self, attrs):
        return {**super().validate(attrs), "user": f.utilisateur(self.user)}


class Connexion(LoginView):
    serializer_class = ConnexionSerializer


class InscriptionVue(Vue):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"

    def post(self, request):
        data = valider(Inscription, request)
        user = services.inscrire_utilisateur(
            password=data["password"], role=vers_base(ROLES, data["role"])[0], **champs_compte(data))
        return Response({**_jetons(user), "user": f.utilisateur(user)}, status=status.HTTP_201_CREATED)


class Moi(Vue):
    def get(self, request):
        return Response(f.utilisateur(request.user))

    def patch(self, request):
        data = valider(Compte, request, partiel=True)
        services.mettre_a_jour_profil(request.user, **champs_compte(data, request.user))
        request.user.refresh_from_db()
        return Response(f.utilisateur(request.user))


class ChangerMotDePasse(Vue):
    """Les anciens jetons sont révoqués : l'app doit enregistrer ceux de la réponse."""

    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"

    def post(self, request):
        ancien, nouveau = request.data.get("old_password"), request.data.get("new_password")
        if not isinstance(ancien, str) or not isinstance(nouveau, str) or not nouveau:
            raise Refus("Saisissez l'ancien et le nouveau mot de passe.")
        services.changer_mot_de_passe(request.user, ancien, nouveau)
        return Response(_jetons(request.user))


class Notifications(Vue):
    def get(self, request):
        return paginer(self, request, request.user.notifications.all(), f.notification)


class NotificationsNonLues(Vue):
    def get(self, request):
        return Response({"count": request.user.notifications.filter(lue=False).count()})


class NotificationLue(Vue):
    def post(self, request, pk):
        if not request.user.notifications.filter(pk=pk).update(lue=True):
            raise services.Introuvable()
        return ok()


class NotificationsToutesLues(Vue):
    def post(self, request):
        request.user.notifications.filter(lue=False).update(lue=True)
        return ok()
