"""Dons, demandes d'aide et besoins."""

import base64
import io

import qrcode
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils.translation import gettext_lazy
from rest_framework import status
from rest_framework.response import Response

from core import services
from core.models import Besoin, DemandeAide, Don, Reservation
from core.services.geo import coordonnees_ville, distance_entre, haversine_km
from core.services.matching import evaluer_don
from core.services.qrcodes import SEPARATEUR, lire_code

from . import format as f
from .champs import BesoinForm, DemandeForm, DonForm
from .outils import Refus, Vue, filtrer_statut, paginer, recherche, valider
from .traductions import STATUT_BESOIN, STATUT_DEMANDE, STATUT_DON, URGENCE, vers_base


def _reel(texte):
    try:
        return float(texte)
    except (TypeError, ValueError):
        return None


def priorite(urgence):
    return vers_base(URGENCE, urgence)[0]


def lieu_du_compte(user):
    """Le site demande un lieu pour chaque demande ou besoin : l'app utilise celui du profil."""
    lieu = user.adresse or user.ville
    if not lieu:
        raise Refus("Ajoutez d'abord votre adresse dans Profil.")
    return lieu[:120]


def historique(objet):
    return Response([f.ligne_historique(h) for h in services.historique(objet)])


def verifier_code(code, don):
    """Le code scanné doit être celui du don affiché à l'écran."""
    if lire_code(str(code or ""))[0] != don.ref:
        raise Refus("Ce code ne correspond pas à ce don.")


# ------------------------------------------------------------------- dons

def dons_visibles(user):
    qs = Don.objects.select_related("categorie", "donateur")
    if user.is_admin:
        return qs
    if user.role == "donateur":
        return qs.filter(donateur=user)
    if user.role == "association":
        return qs.filter(Q(statut="DISPONIBLE") | Q(reservations__association=user)).distinct()
    if user.role == "logistique":
        return qs.filter(missions__livreur=user).distinct()
    return qs.none()


class Dons(Vue):
    def get(self, request):
        user, p = request.user, request.query_params
        qs = dons_visibles(user)
        if p.get("status"):
            qs = filtrer_statut(qs, request, STATUT_DON)
        elif user.role == "association":
            qs = qs.filter(pk__in=services.dons_disponibles())
        if p.get("category", "").isdigit():
            qs = qs.filter(categorie_id=p["category"])
        if q := recherche(request):
            qs = qs.filter(Q(titre__icontains=q) | Q(description__icontains=q) | Q(ref__icontains=q))
        lat, lng, rayon = _reel(p.get("lat")), _reel(p.get("lng")), _reel(p.get("radius_km"))
        if lat is None or lng is None:
            return paginer(self, request, qs, lambda d: f.don(d, request))
        dons = [(haversine_km(lat, lng, d.latitude, d.longitude), d) for d in qs]
        if rayon:
            dons = [x for x in dons if x[0] is not None and x[0] <= rayon]
        dons.sort(key=lambda x: (x[0] is None, x[0] or 0))
        return paginer(self, request, dons, lambda x: f.don(x[1], request, x[0]))

    def post(self, request):
        data = valider(DonForm, request)
        champs = _champs_don(data)
        champs.setdefault("localisation", "")
        champs["localisation"] = champs["localisation"] or lieu_du_compte(request.user)
        champs["description"] = champs.get("description") or champs["titre"]
        champs.setdefault("date_limite", None)
        _placer(champs)
        don = services.publier_don(request.user, photo=data.get("photo"), **champs)
        return Response(f.don(don, request), status=status.HTTP_201_CREATED)


def _champs_don(data):
    noms = {"title": "titre", "category": "categorie", "description": "description", "quantity": "quantite",
            "condition": "etat", "address": "localisation", "expiry_date": "date_limite"}
    champs = {fr: data[en] for en, fr in noms.items() if en in data}
    if data.get("latitude") is not None:
        champs["latitude"], champs["longitude"] = data["latitude"], data["longitude"]
    return champs


def _placer(champs):
    if champs.get("latitude") is None and (position := coordonnees_ville(champs["localisation"])):
        champs["latitude"], champs["longitude"] = position


class DonDetail(Vue):
    def get(self, request, pk):
        return Response(f.don(get_object_or_404(dons_visibles(request.user), pk=pk), request))

    def patch(self, request, pk):
        don = get_object_or_404(dons_visibles(request.user), pk=pk)
        data = valider(DonForm, request, partiel=True)
        champs = {k: v for k, v in _champs_don(data).items()
                  if not (k in ("description", "localisation") and not v)}
        if champs.get("localisation", don.localisation) != don.localisation:
            _placer(champs)
        don = services.modifier_don(pk, request.user, photo=data.get("photo"), **champs)
        return Response(f.don(don, request))

    def delete(self, request, pk):
        get_object_or_404(dons_visibles(request.user), pk=pk)
        services.changer_statut_don(pk, "ANNULE", request.user, "Annulé par le donateur")
        return Response(status=status.HTTP_204_NO_CONTENT)


class DonHistorique(Vue):
    def get(self, request, pk):
        return historique(get_object_or_404(dons_visibles(request.user), pk=pk))


class DonQr(Vue):
    """QR code à présenter : même contenu que celui du site, donc lisible des deux côtés."""

    def get(self, request, pk):
        don, user = get_object_or_404(dons_visibles(request.user), pk=pk), request.user
        presente = (
            user.role in ("donateur", "admin")
            or (user.role == "association" and don.statut in ("RECU", "DISTRIBUE"))
            or (user.role == "logistique"
                and don.missions.filter(livreur=user, statut__in=("RECUPERE", "EN_LIVRAISON", "LIVRE")).exists())
        )
        if not presente:
            raise services.PermissionRefusee()
        lien = request.build_absolute_uri(reverse("don_detail", args=[don.pk]))
        image = io.BytesIO()
        qrcode.make(f"{don.ref} {SEPARATEUR} {lien}").save(image, format="PNG")
        return Response({"reference": don.ref, "code": don.ref,
                         "image": "data:image/png;base64," + base64.b64encode(image.getvalue()).decode()})


class DonCandidats(Vue):
    """Demandes validées et besoins actifs de l'association que ce don peut couvrir."""

    roles = ("association",)

    def get(self, request, pk):
        don = get_object_or_404(dons_visibles(request.user), pk=pk)
        km = distance_entre(request.user, don)
        demandes = DemandeAide.objects.filter(
            association=request.user, statut="VALIDE", categorie=don.categorie,
        ).exclude(reservations__statut__in=Reservation.ACTIVES).select_related("categorie")
        besoins = services.besoins_visibles(request.user).filter(
            statut="ACTIF", categorie=don.categorie, quantite_restante__gt=0)
        lignes = [("request", d, d.titre, d.quantite) for d in demandes]
        lignes += [("need", b, b.description, b.quantite_restante) for b in besoins]
        resultat = []
        for genre, objet, titre, quantite in lignes:
            score, criteres = evaluer_don(objet, don, km, quantite=quantite)
            resultat.append({"type": genre, "id": objet.pk, "title": titre, "quantity": quantite,
                             "urgency": URGENCE[objet.priorite], "score": score, "criteria": f.criteres(criteres)})
        return Response(sorted(resultat, key=lambda x: -x["score"]))


class DonRetirer(Vue):
    """Modération : l'administrateur retire un don disponible et prévient le donateur."""

    roles = ("admin",)

    def post(self, request, pk):
        motif = str(request.data.get("reason", "")).strip()
        if not motif:
            raise Refus("Indiquez le motif du retrait.")
        don = services.changer_statut_don(pk, "ANNULE", request.user, motif[:200])
        services.notifier(don.donateur, gettext_lazy("Don retiré : %(don)s"),
                          gettext_lazy("Un administrateur a retiré votre don. Motif : %(motif)s"),
                          reverse("don_detail", args=[don.pk]), don=don.titre, motif=motif)
        return Response(f.don(don, request))


# --------------------------------------------------------------- demandes

def demandes_visibles(user):
    return services.demandes_visibles(user).select_related("categorie", "beneficiaire", "association")


def _champs_demande(data):
    champs = {fr: data[en] for en, fr in {"title": "titre", "category": "categorie", "quantity": "quantite"}.items()
              if en in data}
    if "reason" in data:
        champs["description"], champs["motif"] = data["reason"], data["reason"][:200]
    if "urgency" in data:
        champs["priorite"] = priorite(data["urgency"])
    return champs


class Demandes(Vue):
    def get(self, request):
        user = request.user
        if user.role == "association" and request.query_params.get("status") == "PENDING":
            qs = services.demandes_en_attente().select_related("categorie", "beneficiaire", "association")
            qs = qs if services.association_verifiee(user) else qs.none()
        else:
            qs = filtrer_statut(demandes_visibles(user), request, STATUT_DEMANDE)
        if q := recherche(request):
            qs = qs.filter(titre__icontains=q)
        return paginer(self, request, qs, lambda d: f.demande(d, user))

    def post(self, request):
        if request.user.role != "beneficiaire":
            raise services.PermissionRefusee()
        demande = services.soumettre_demande(
            request.user, localisation=lieu_du_compte(request.user), **_champs_demande(valider(DemandeForm, request)))
        return Response(f.demande(demande, request.user), status=status.HTTP_201_CREATED)


class DemandeDetail(Vue):
    def get(self, request, pk):
        return Response(f.demande(get_object_or_404(demandes_visibles(request.user), pk=pk), request.user))

    def patch(self, request, pk):
        get_object_or_404(demandes_visibles(request.user), pk=pk)
        data = valider(DemandeForm, request, partiel=True)
        services.modifier_demande(pk, request.user, **_champs_demande(data))
        return self.get(request, pk)

    def delete(self, request, pk):
        get_object_or_404(demandes_visibles(request.user), pk=pk)
        services.annuler_demande(pk, request.user)
        return Response(status=status.HTTP_204_NO_CONTENT)


class DemandeAction(Vue):
    """validate, reject (association) ; confirm-received (bénéficiaire)."""

    def post(self, request, pk, action):
        demande, user = get_object_or_404(demandes_visibles(request.user), pk=pk), request.user
        if action == "validate":
            services.traiter_demande(pk, "VALIDE", user)
        elif action == "reject":
            services.traiter_demande(pk, "REFUSE", user, str(request.data.get("reason", "")))
        elif code := request.data.get("qr"):
            reservation = demande.reservations.filter(statut="CONFIRMEE").select_related("don").first()
            if reservation is None:
                raise Refus("Aucun don n'est lié à cette demande.")
            verifier_code(code, reservation.don)
            services.confirmer_par_code(code, user)
        else:
            services.confirmer_reception_demande(pk, user)
        return Response(f.demande(demandes_visibles(user).get(pk=pk), user))


class DemandeHistorique(Vue):
    def get(self, request, pk):
        return historique(get_object_or_404(demandes_visibles(request.user), pk=pk))


class DemandeDons(Vue):
    roles = ("association",)

    def get(self, request, pk):
        demande = get_object_or_404(demandes_visibles(request.user), pk=pk)
        return Response([f.don_recommande(d, request) for d in services.dons_compatibles(demande)])


# ---------------------------------------------------------------- besoins

def _champs_besoin(data):
    champs = {fr: data[en] for en, fr in {"title": "description", "category": "categorie", "quantity": "quantite"}.items()
              if en in data}
    if "urgency" in data:
        champs["priorite"] = priorite(data["urgency"])
    return champs


class Besoins(Vue):
    roles = ("association", "admin")

    def get(self, request):
        qs = filtrer_statut(services.besoins_visibles(request.user), request, STATUT_BESOIN)
        if q := recherche(request):
            qs = qs.filter(description__icontains=q)
        return paginer(self, request, qs, f.besoin)

    def post(self, request):
        if request.user.is_admin:
            raise services.PermissionRefusee("Un besoin doit être déclaré depuis un compte association.")
        besoin = services.creer_besoin(request.user, localisation=lieu_du_compte(request.user),
                                       **_champs_besoin(valider(BesoinForm, request)))
        return Response(f.besoin(services.besoins_visibles(request.user).get(pk=besoin.pk)),
                        status=status.HTTP_201_CREATED)


class BesoinDetail(Vue):
    roles = ("association",)

    def get(self, request, pk):
        return Response(f.besoin(get_object_or_404(services.besoins_visibles(request.user), pk=pk)))

    def patch(self, request, pk):
        get_object_or_404(services.besoins_visibles(request.user), pk=pk)
        if "status" in request.data:
            codes = vers_base(STATUT_BESOIN, request.data["status"])
            if not codes:
                raise Refus("Statut inconnu.")
            services.changer_statut_besoin(pk, Besoin.Statut(codes[0]), request.user)
        else:
            services.modifier_besoin(pk, request.user, **_champs_besoin(valider(BesoinForm, request, partiel=True)))
        return self.get(request, pk)


class BesoinDons(Vue):
    roles = ("association",)

    def get(self, request, pk):
        besoin = get_object_or_404(services.besoins_visibles(request.user), pk=pk)
        return Response([f.don_recommande(d, request) for d in services.dons_pour_besoin(besoin)])
