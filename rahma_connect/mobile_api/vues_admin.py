"""Tableaux de bord, impact, signalements, catégories et espace administrateur."""

from datetime import timedelta

from django.db import transaction
from django.db.models import Count, F, Q, Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.response import Response

from core import services
from core.models import (
    Besoin, Categorie, DemandeAide, Don, HistoriqueStatut, Mission, Reservation, Signalement, Stock, Utilisateur,
)
from core.services.accounts import _definir_mot_de_passe
from core.services.statistiques import _depuis, _derniers_mois

from . import format as f
from .champs import CompteAdmin, Inscription, SignalementForm
from .outils import Refus, Vue, filtrer_statut, paginer, recherche, valider
from .traductions import (
    OBJETS, ROLES, STATUT_DEMANDE, STATUT_DON, STATUT_MISSION, STATUT_SIGNALEMENT, vers_base,
)
from .vues_compte import champs_compte
from .vues_dons import demandes_visibles, dons_visibles
from .vues_logistique import missions_visibles

URGENTES = ("ELEVEE", "URGENTE")
CATEGORIES_IMPACT = {
    "meals_saved": "Alimentation", "clothes": "Vêtements", "supplies": "Éducation",
    "equipment": "Informatique", "home": "Maison",
}


def _par_categorie(qs, n=5):
    lignes = qs.values("categorie__nom").annotate(n=Count("pk")).order_by("-n", "categorie__nom")[:n]
    return [{"name": x["categorie__nom"], "count": x["n"]} for x in lignes]


def _par_statut(modele, table):
    compte = dict(modele.objects.order_by().values_list("statut").annotate(n=Count("pk")))
    return [{"status": en, "count": compte.get(fr, 0)} for fr, en in table.items()]


# ------------------------------------------------------- tableaux de bord

def _donateur(user):
    n = dict(Don.objects.filter(donateur=user).order_by().values_list("statut").annotate(n=Count("pk")))
    return {
        "total": sum(n.values()), "available": n.get("DISPONIBLE", 0), "pending": n.get("RESERVE", 0),
        "in_delivery": n.get("COLLECTE", 0), "distributed": n.get("RECU", 0) + n.get("DISTRIBUE", 0),
    }


def _beneficiaire(user):
    n = dict(DemandeAide.objects.filter(beneficiaire=user).order_by().values_list("statut").annotate(n=Count("pk")))
    return {
        "total": sum(n.values()), "pending": n.get("EN_ATTENTE", 0),
        "validated": n.get("VALIDE", 0) + n.get("DON_TROUVE", 0),
        "in_progress": n.get("EN_LIVRAISON", 0), "received": n.get("RECU", 0),
    }


def _association(user):
    suivies = DemandeAide.objects.filter(association=user)
    recus = Don.objects.filter(reservations__association=user, reservations__statut="CONFIRMEE").distinct()
    stock = Stock.objects.filter(association=user)
    verifiee = services.association_verifiee(user)
    return {
        "active_needs": Besoin.objects.filter(association=user, statut="ACTIF").count(),
        "pending_requests": services.demandes_en_attente().count() if verifiee else 0,
        "to_reserve": suivies.filter(statut="VALIDE").exclude(reservations__statut__in=Reservation.ACTIVES).count(),
        "donations_received": recus.filter(statut__in=("RECU", "DISTRIBUE")).count(),
        "distributed": recus.filter(statut="DISTRIBUE").count(),
        "beneficiaries": suivies.exclude(statut="REFUSE").values("beneficiaire").distinct().count(),
        "stock_total": stock.aggregate(n=Sum("quantite_actuelle"))["n"] or 0,
        "low_stock": [s.nom for s in stock if s.est_faible],
        "available_donations": services.dons_disponibles().count(),
        "most_requested": _par_categorie(suivies),
    }


def _livreur(user):
    miennes = Mission.objects.filter(livreur=user)
    return {
        "total": miennes.count(), "done": miennes.filter(statut="LIVRE").count(),
        "ongoing": miennes.exclude(statut="LIVRE").count(),
        "available": Mission.objects.filter(livreur__isnull=True).count(),
    }


def _admin(user):
    urgentes = DemandeAide.objects.filter(statut="EN_ATTENTE", priorite__in=URGENTES)
    associations = Utilisateur.objects.filter(role="association")
    return {
        "users": Utilisateur.objects.count(), "blocked_users": Utilisateur.objects.filter(is_active=False).count(),
        "associations": associations.count(),
        "associations_to_verify": associations.filter(
            is_active=True, profil_association__statut_verification="EN_ATTENTE").count(),
        "partners": Utilisateur.objects.filter(role="logistique").count(),
        "donations": Don.objects.count(), "requests": DemandeAide.objects.count(),
        "active_needs": Besoin.objects.filter(statut="ACTIF").count(),
        "deliveries": Mission.objects.count(), "deliveries_waiting": Mission.objects.filter(statut="CREE").count(),
        "urgent_requests": urgentes.count(),
        "urgent_unanswered": urgentes.filter(date_creation__lt=timezone.now() - timedelta(hours=24)).count(),
        "open_reports": Signalement.objects.exclude(statut="TRAITE").count(),
    }


class TableauDeBord(Vue):
    def get(self, request):
        role = request.user.role
        calcul = {"donateur": _donateur, "beneficiaire": _beneficiaire, "association": _association,
                  "logistique": _livreur, "admin": _admin}[role]
        return Response({"role": ROLES[role], **calcul(request.user)})


def impact():
    chiffres = services.impact()
    redistribues = Don.objects.filter(pk__in=services.dons_redistribues().values("pk"))
    unites = dict(redistribues.order_by().values_list("categorie__nom").annotate(n=Sum("quantite")))
    return {
        "beneficiaries_helped": chiffres["beneficiaires_aides"],
        "donations_redistributed": chiffres["dons_redistribues"], "deliveries_done": chiffres["livraisons"],
        **{cle: unites.get(nom, 0) for cle, nom in CATEGORIES_IMPACT.items()},
    }


class Impact(Vue):
    def get(self, request):
        return Response(impact())


class Beneficiaires(Vue):
    """Personnes dont l'association a validé une demande."""

    roles = ("association",)

    def get(self, request):
        suivies = Q(demandes__association=request.user) & ~Q(demandes__statut__in=("REFUSE", "EN_ATTENTE"))
        qs = Utilisateur.objects.annotate(
            total=Count("demandes", filter=suivies),
            recues=Count("demandes", filter=suivies & Q(demandes__statut="RECU")),
        ).filter(total__gt=0).order_by("nom")
        return Response([{"id": b.pk, "full_name": b.nom, "phone": b.telephone, "address": b.adresse or b.ville,
                          "requests": b.total, "received": b.recues} for b in qs])


# ------------------------------------------------------------- catégories

class Categories(Vue):
    def get(self, request):
        qs = Categorie.objects.all() if request.user.is_admin else Categorie.objects.filter(active=True)
        return Response([f.categorie(c) for c in qs])

    def post(self, request):
        nom = str(request.data.get("name", "")).strip()
        if len(nom) > 80:
            raise Refus("Le nom est trop long (80 caractères au maximum).")
        return Response(f.categorie(services.creer_categorie(request.user, nom=nom)), status=status.HTTP_201_CREATED)


class CategorieBasculer(Vue):
    roles = ("admin",)

    def post(self, request, pk):
        return Response(f.categorie(services.basculer_categorie(pk, request.user)))


# ----------------------------------------------------------- signalements

class Signalements(Vue):
    def get(self, request):
        qs = Signalement.objects.select_related("auteur")
        if not request.user.is_admin:
            qs = qs.filter(auteur=request.user)
        return paginer(self, request, filtrer_statut(qs, request, STATUT_SIGNALEMENT), f.signalement)

    def post(self, request):
        data, user = valider(SignalementForm, request), request.user
        genre, pk, don, demande = data.get("kind"), data.get("object_id"), None, None
        if genre == "donation":
            don = get_object_or_404(dons_visibles(user), pk=pk)
        elif genre == "delivery":
            don = get_object_or_404(missions_visibles(user), pk=pk).don
        elif genre == "request":
            demande = get_object_or_404(demandes_visibles(user), pk=pk)
        s = services.creer_signalement(user, motif=data["reason"][:120], description=data["reason"],
                                       don=don, demande=demande)
        return Response(f.signalement(s), status=status.HTTP_201_CREATED)


class SignalementTraiter(Vue):
    roles = ("admin",)

    def post(self, request, pk):
        return Response(f.signalement(services.traiter_signalement(pk, request.user, "TRAITE")))


# --------------------------------------------------- espace administrateur

class Statistiques(Vue):
    roles = ("admin",)

    def get(self, request):
        mois = [f"{a}-{m:02d}" for a, m in _derniers_mois(6)]

        def par_mois(modele, champ):
            compte = dict.fromkeys(mois, 0)
            for date in modele.objects.filter(**{f"{champ}__gte": _depuis(6)}).values_list(champ, flat=True):
                cle = timezone.localtime(date).strftime("%Y-%m")
                if cle in compte:
                    compte[cle] += 1
            return list(compte.values())

        acceptees = DemandeAide.objects.exclude(statut__in=("CREE", "EN_ATTENTE", "ANNULEE", "REFUSE"))
        total = acceptees.count()
        faibles = Stock.objects.filter(quantite_actuelle__lt=F("stock_min")).select_related("association")[:10]
        return Response({
            "months": mois, "donations_per_month": par_mois(Don, "date_publication"),
            "requests_per_month": par_mois(DemandeAide, "date_creation"),
            "donations_by_status": _par_statut(Don, STATUT_DON),
            "requests_by_status": _par_statut(DemandeAide, STATUT_DEMANDE),
            "deliveries_by_status": _par_statut(Mission, STATUT_MISSION),
            "donations_by_category": _par_categorie(Don.objects.all(), 10),
            "requests_by_category": _par_categorie(DemandeAide.objects.all(), 10),
            "satisfaction_rate": round(100 * acceptees.filter(statut="RECU").count() / total) if total else None,
            "low_stock": [{"name": s.nom, "association": s.association.nom if s.association else "",
                           "current": s.quantite_actuelle, "minimum": s.stock_min} for s in faibles],
            "impact": impact(),
        })


class Activite(Vue):
    """Les 100 derniers changements de statut."""

    roles = ("admin",)

    def get(self, request):
        qs = HistoriqueStatut.objects.select_related("acteur").order_by("-date", "-pk")
        genre = request.query_params.get("kind")
        if genre:
            qs = qs.filter(objet_type__in=[fr for fr, (en, _s) in OBJETS.items() if en == genre])
        lignes = list(qs[:100])
        titres = {}
        for objet, modele, champ in (("don", Don, "titre"), ("demande", DemandeAide, "titre"),
                                     ("reservation", Reservation, "don__titre"), ("mission", Mission, "don__titre")):
            ids = {h.objet_id for h in lignes if h.objet_type == objet}
            for pk, titre in modele.objects.filter(pk__in=ids).values_list("pk", champ):
                titres[objet, pk] = titre
        return Response([{**f.ligne_historique(h), "title": titres.get((h.objet_type, h.objet_id))} for h in lignes])


class Comptes(Vue):
    roles = ("admin",)

    def get(self, request):
        p, qs = request.query_params, Utilisateur.objects.order_by("-date_joined", "-pk")
        if p.get("role"):
            qs = qs.filter(role__in=vers_base(ROLES, p["role"]))
        if p.get("unverified"):
            qs = qs.filter(role="association").exclude(profil_association__statut_verification="VERIFIEE")
        if p.get("blocked"):
            qs = qs.filter(is_active=False)
        if q := recherche(request):
            qs = qs.filter(Q(nom__icontains=q) | Q(email__icontains=q) | Q(telephone__icontains=q))
        return paginer(self, request, qs, f.utilisateur_admin)

    @transaction.atomic
    def post(self, request):
        data = valider(Inscription, request)  # jamais de compte administrateur, comme à l'inscription
        user = services.inscrire_utilisateur(
            password=data["password"], role=vers_base(ROLES, data["role"])[0], **champs_compte(data))
        if user.role == "association":
            services.verifier_association(user.profil_association.pk, request.user, "VERIFIEE")
        return Response(f.utilisateur_admin(user), status=status.HTTP_201_CREATED)


class CompteDetail(Vue):
    roles = ("admin",)

    def get(self, request, pk):
        return Response(f.utilisateur_admin(get_object_or_404(Utilisateur, pk=pk)))

    @transaction.atomic
    def patch(self, request, pk):
        cible = get_object_or_404(Utilisateur, pk=pk)
        if cible.is_admin and cible.pk != request.user.pk:
            raise services.PermissionRefusee("Vous ne pouvez pas modifier un autre administrateur.")
        data = valider(CompteAdmin, request, partiel=True)
        services.mettre_a_jour_profil(cible, **champs_compte(data, cible))
        if data.get("password"):
            _definir_mot_de_passe(cible, data["password"])
        cible.refresh_from_db()
        return Response(f.utilisateur_admin(cible))


class CompteAction(Vue):
    roles = ("admin",)

    def post(self, request, pk, action):
        cible = get_object_or_404(Utilisateur, pk=pk)
        if action in ("block", "unblock"):
            if cible.is_active == (action == "block"):
                services.basculer_statut_utilisateur(pk, request.user)
        elif cible.role != "association":
            raise Refus("Ce compte n'est pas une association.")
        else:
            profil = services.assurer_profil(cible)
            services.verifier_association(profil.pk, request.user, "VERIFIEE" if action == "verify" else "REFUSEE")
        return Response(f.utilisateur_admin(Utilisateur.objects.get(pk=pk)))
