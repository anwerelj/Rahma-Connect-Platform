"""Réservations, missions de livraison et stock."""

from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.response import Response

from core import services
from core.models import Mission, Reservation, Stock

from . import format as f
from .champs import ReservationForm, StockForm
from .outils import Refus, Vue, filtrer_statut, paginer, recherche, valider
from .traductions import STATUT_MISSION, STATUT_RESERVATION, vers_base
from .vues_dons import historique, verifier_code


# ----------------------------------------------------------- réservations

def reservations_visibles(user):
    qs = Reservation.objects.select_related("don__categorie", "don__donateur", "association").prefetch_related(
        "don__missions")
    if user.is_admin:
        return qs
    if user.role == "donateur":
        return qs.filter(don__donateur=user)
    if user.role == "association":
        return qs.filter(association=user)
    return qs.none()


class Reservations(Vue):
    def get(self, request):
        qs, arrives = reservations_visibles(request.user), ("RECU", "DISTRIBUE")
        code = request.query_params.get("status")
        if code == "COMPLETED":  # dans la base : réservation confirmée dont le don est arrivé
            qs = qs.filter(statut="CONFIRMEE", don__statut__in=arrives)
        else:
            qs = filtrer_statut(qs, request, STATUT_RESERVATION)
            if code == "CONFIRMED":
                qs = qs.exclude(don__statut__in=arrives)
        if q := recherche(request):
            qs = qs.filter(don__titre__icontains=q)
        return paginer(self, request, qs, lambda r: f.reservation(r, request))

    def post(self, request):
        data = valider(ReservationForm, request)
        if request.user.role != "association":
            raise services.PermissionRefusee()
        r = services.reserver_don(data["donation"], request.user, demande=data.get("request"), besoin=data.get("need"))
        return Response(f.reservation(r, request), status=status.HTTP_201_CREATED)


class ReservationAction(Vue):
    """
    Donateur    : confirm, refuse, handover (« j'ai remis le don »)
    Association : request-delivery (demander un livreur), receive, distribute
    """

    def post(self, request, pk, action):
        user = request.user
        r = get_object_or_404(reservations_visibles(user), pk=pk)
        attendu = "donateur" if action in ("confirm", "refuse", "handover") else "association"
        if user.role != attendu:
            raise services.PermissionRefusee()
        mission = r.don.missions.first()
        if action == "confirm":
            services.repondre_reservation(pk, "CONFIRMEE", user)
        elif action == "refuse":
            services.repondre_reservation(pk, "REFUSEE", user)
        elif r.statut != "CONFIRMEE":
            raise Refus("Cette réservation n'est pas confirmée.")
        elif action == "request-delivery":
            services.creer_mission(r.don_id, user)
        elif action == "handover":
            if mission:
                raise Refus("Un livreur est prévu : c'est lui qui confirme la collecte.")
            services.changer_statut_don(r.don_id, "COLLECTE", user)
        elif action == "distribute":
            services.changer_statut_don(r.don_id, "DISTRIBUE", user)
        elif code := request.data.get("qr"):
            verifier_code(code, r.don)
            services.confirmer_par_code(code, user)
        elif mission:
            raise Refus("Scannez le QR code du don pour confirmer la livraison.")
        else:
            services.changer_statut_don(r.don_id, "RECU", user)
        return Response(f.reservation(reservations_visibles(user).get(pk=pk), request))


# --------------------------------------------------------------- missions

def missions_visibles(user):
    if user.role == "donateur":
        return Mission.objects.filter(don__donateur=user).select_related("don", "association", "livreur")
    return services.missions_visibles(user)


class Missions(Vue):
    def get(self, request):
        user = request.user
        if user.role == "logistique":
            if request.query_params.get("scope") == "available":
                return paginer(self, request, services.missions_libres(user), lambda m: f.mission(m, user))
            qs = missions_visibles(user).filter(livreur=user)
        else:
            qs = missions_visibles(user)
        qs = filtrer_statut(qs, request, STATUT_MISSION)
        if q := recherche(request):
            qs = qs.filter(Q(don__titre__icontains=q) | Q(don__ref__icontains=q))
        return paginer(self, request, qs, lambda m: f.mission(m, user))


class MissionDetail(Vue):
    def get(self, request, pk):
        return Response(f.mission(get_object_or_404(missions_visibles(request.user), pk=pk), request.user))


class MissionAccepter(Vue):
    roles = ("logistique",)

    def post(self, request, pk):
        get_object_or_404(missions_visibles(request.user), pk=pk)
        services.avancer_mission(pk, "ACCEPTE", request.user)
        return Response(f.mission(missions_visibles(request.user).get(pk=pk), request.user))


class MissionStatut(Vue):
    roles = ("logistique",)

    def post(self, request, pk):
        mission = get_object_or_404(missions_visibles(request.user), pk=pk, livreur=request.user)
        codes = vers_base(STATUT_MISSION, request.data.get("status"))
        if not codes:
            raise Refus("Statut inconnu.")
        if codes[0] == "RECUPERE":  # la collecte se confirme avec le code du don
            verifier_code(request.data.get("qr"), mission.don)
            services.confirmer_par_code(request.data["qr"], request.user)
        else:
            services.avancer_mission(pk, codes[0], request.user)
        return Response(f.mission(missions_visibles(request.user).get(pk=pk), request.user))


class MissionHistorique(Vue):
    def get(self, request, pk):
        return historique(get_object_or_404(missions_visibles(request.user), pk=pk))


# ------------------------------------------------------------------ stock

def stocks_visibles(user):
    qs = Stock.objects.select_related("categorie", "association")
    return qs if user.is_admin else qs.filter(association=user)


class Stocks(Vue):
    roles = ("association", "admin")

    def get(self, request):
        qs = stocks_visibles(request.user)
        if q := recherche(request):
            qs = qs.filter(Q(nom__icontains=q) | Q(association__nom__icontains=q))
        return paginer(self, request, qs, f.stock)

    def post(self, request):
        if request.user.is_admin:
            raise services.PermissionRefusee()
        d = valider(StockForm, request)
        s = services.creer_stock(request.user, nom=d["name"], categorie=d["category"], quantite_actuelle=d["current"],
                                 stock_min=d["minimum"], stock_max=d["maximum"])
        return Response(f.stock(s), status=status.HTTP_201_CREATED)


class StockDetail(Vue):
    roles = ("association",)

    @transaction.atomic
    def patch(self, request, pk):
        s = get_object_or_404(stocks_visibles(request.user), pk=pk)
        d = valider(StockForm, request, partiel=True)
        mini, maxi = d.get("minimum", s.stock_min), d.get("maximum", s.stock_max)
        if (mini, maxi) != (s.stock_min, s.stock_max):
            s = services.modifier_seuils_stock(pk, request.user, stock_min=mini, stock_max=maxi)
        if d.get("current", s.quantite_actuelle) != s.quantite_actuelle:
            s = services.enregistrer_mouvement_stock(pk, "AJUSTEMENT", d["current"], request.user)
        return Response(f.stock(stocks_visibles(request.user).get(pk=pk)))
