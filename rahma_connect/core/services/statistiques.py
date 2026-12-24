"""
Tableaux de bord (BF10) et mesure de l'impact social (BF13).

Lecture seule : ces fonctions ne font que compter. Elles renvoient des structures
simples (listes / dictionnaires) utilisées telles quelles par les pages web et par
l'API mobile, pour que les deux affichent exactement les mêmes chiffres.

Format commun :
    indicateur : {"cle", "label", "value"}
    graphique  : {"cle", "titre", "type": "barres" | "colonnes", "items": [{"label", "value", "pct", "alerte"}]}
"""

from datetime import datetime

from django.db.models import Count, Q, Sum
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from ..data import traduire_nom
from ..models import Besoin, DemandeAide, Don, Mission, Priorite, Reservation, Stock, Utilisateur

R = Utilisateur.Role
D = Don.Statut
S = DemandeAide.Statut
M = Mission.Statut

MOIS_COURTS = [gettext_lazy("janv."), gettext_lazy("févr."), gettext_lazy("mars"), gettext_lazy("avr."), gettext_lazy("mai"), gettext_lazy("juin"),
               gettext_lazy("juil."), gettext_lazy("août"), gettext_lazy("sept."), gettext_lazy("oct."), gettext_lazy("nov."), gettext_lazy("déc.")]


# ---------------------------------------------------------------------------
# Petites briques
# ---------------------------------------------------------------------------

def _indicateur(cle, label, value):
    return {"cle": cle, "label": label, "value": value}


def _graphique(cle, titre, items, type_="barres", vide=None):
    """Ajoute à chaque élément sa part (en %) de la plus grande valeur, pour dessiner les barres."""
    maximum = max((item["value"] for item in items), default=0)
    for item in items:
        item.setdefault("alerte", False)
        item["pct"] = round(item["value"] * 100 / maximum) if maximum else 0
    total = sum(item["value"] for item in items)
    return {"cle": cle, "titre": titre, "type": type_, "items": items, "total": total,
            "vide": vide or _("Pas encore de données.")}


def _par_statut(qs, choix):
    """Nombre d'objets par statut, dans l'ordre du cycle de vie (statuts vides omis)."""
    compte = dict(qs.values_list("statut").annotate(n=Count("pk")))
    return [{"label": label, "value": compte[code]} for code, label in choix if compte.get(code)]


def _derniers_mois(nombre=6):
    """[(année, mois), ...] des `nombre` derniers mois, du plus ancien au mois courant."""
    aujourd_hui = timezone.localdate()
    annee, mois = aujourd_hui.year, aujourd_hui.month
    resultat = []
    for _i in range(nombre):
        resultat.append((annee, mois))
        mois -= 1
        if mois == 0:
            annee, mois = annee - 1, 12
    return resultat[::-1]


def _par_mois(dates, nombre=6):
    """Compte des dates (datetime) par mois sur les `nombre` derniers mois."""
    mois = _derniers_mois(nombre)
    compte = dict.fromkeys(mois, 0)
    for date in dates:
        if date is None:
            continue
        local = timezone.localtime(date)
        cle = (local.year, local.month)
        if cle in compte:
            compte[cle] += 1
    return [{"label": MOIS_COURTS[m - 1], "value": compte[(a, m)]} for a, m in mois]


def _depuis(nombre=6):
    annee, mois = _derniers_mois(nombre)[0]
    return timezone.make_aware(datetime(annee, mois, 1))


# ---------------------------------------------------------------------------
# Impact social (BF13)
# ---------------------------------------------------------------------------

# Repas sauvés : estimation, les dons n'ont ni poids ni nombre de portions.
CATEGORIE_ALIMENTAIRE = "Alimentation"
REPAS_PAR_ARTICLE = 1


def dons_redistribues(dons=None):
    """
    Dons arrivés jusqu'aux bénéficiaires :
    - distribués par une association (statut DISTRIBUE), ou
    - réservés pour une demande d'aide dont le bénéficiaire a confirmé la réception.
    """
    dons = Don.objects.all() if dons is None else dons
    return dons.filter(
        Q(statut=D.DISTRIBUE)
        | Q(reservations__statut=Reservation.Statut.CONFIRMEE, reservations__demande__statut=S.RECU)
    ).distinct()


def impact(dons=None, demandes=None, missions=None):
    """
    Chiffres d'impact, pour toute la plateforme ou pour un périmètre donné
    (ex. les dons d'un donateur, les demandes suivies par une association).
    """
    dons = Don.objects.all() if dons is None else dons
    demandes = DemandeAide.objects.all() if demandes is None else demandes
    missions = Mission.objects.all() if missions is None else missions

    redistribues = Don.objects.filter(pk__in=dons_redistribues(dons).values("pk"))
    par_categorie = list(
        redistribues.values("categorie__nom")
        .annotate(unites=Sum("quantite"))
        .order_by("-unites", "categorie__nom")
    )
    articles_alimentaires = sum(c["unites"] for c in par_categorie if c["categorie__nom"] == CATEGORIE_ALIMENTAIRE)
    return {
        "beneficiaires_aides": demandes.filter(statut=S.RECU).values("beneficiaire").distinct().count(),
        "demandes_satisfaites": demandes.filter(statut=S.RECU).count(),
        "dons_redistribues": redistribues.count(),
        "unites_distribuees": redistribues.aggregate(total=Sum("quantite"))["total"] or 0,
        "repas_sauves": articles_alimentaires * REPAS_PAR_ARTICLE,
        "livraisons": missions.filter(statut=M.LIVRE).count(),
        "par_categorie": [{"label": _(c["categorie__nom"]), "value": c["unites"]} for c in par_categorie],
    }


def indicateurs_impact(chiffres):
    return [
        _indicateur("beneficiaires_aides", _("Bénéficiaires aidés"), chiffres["beneficiaires_aides"]),
        _indicateur("dons_redistribues", _("Dons redistribués"), chiffres["dons_redistribues"]),
        _indicateur("unites_distribuees", _("Articles distribués"), chiffres["unites_distribuees"]),
        _indicateur("repas_sauves", _("Repas sauvés (estimation)"), chiffres["repas_sauves"]),
        _indicateur("livraisons", _("Livraisons réalisées"), chiffres["livraisons"]),
    ]


def graphique_impact(chiffres):
    return _graphique(
        "par_categorie", _("Ressources distribuées par catégorie (articles)"), chiffres["par_categorie"],
        vide=_("Aucun don n'a encore été distribué."),
    )


def categories_plus_demandees(demandes=None, limite=5):
    """Catégories les plus demandées (nombre de demandes d'aide, annulées exclues)."""
    demandes = DemandeAide.objects.all() if demandes is None else demandes
    lignes = (
        demandes.exclude(statut=S.ANNULEE)
        .values("categorie__nom").annotate(n=Count("pk"))
        .order_by("-n", "categorie__nom")[:limite]
    )
    return _graphique(
        "categories_demandees", _("Catégories les plus demandées"),
        [{"label": _(ligne["categorie__nom"]), "value": ligne["n"]} for ligne in lignes],
        vide=_("Aucune demande pour le moment."),
    )


# ---------------------------------------------------------------------------
# Tableaux de bord par rôle (BF10)
# ---------------------------------------------------------------------------

def _tableau_donateur(user):
    mine = Don.objects.filter(donateur=user)
    redistribues = dons_redistribues(mine).count()
    aides = DemandeAide.objects.filter(
        statut=S.RECU, reservations__don__donateur=user,
        reservations__statut=Reservation.Statut.CONFIRMEE,
    ).values("beneficiaire").distinct().count()
    return {
        "indicateurs": [
            _indicateur("mes_dons", _("Mes dons"), mine.count()),
            _indicateur("en_attente", _("En attente"), mine.filter(statut__in=(D.DISPONIBLE, D.RESERVE)).count()),
            _indicateur("en_livraison", _("En livraison"), mine.filter(statut=D.COLLECTE).count()),
            _indicateur("distribues", _("Distribués"), redistribues),
        ],
        "graphiques": [
            _graphique("par_statut", _("Mes dons par statut"), _par_statut(mine, D.choices),
                       vide=_("Vous n'avez pas encore publié de don.")),
            _graphique("par_categorie", _("Mes dons par catégorie"), [
                {"label": _(c["categorie__nom"]), "value": c["n"]}
                for c in mine.values("categorie__nom").annotate(n=Count("pk")).order_by("-n", "categorie__nom")
            ], vide=_("Vous n'avez pas encore publié de don.")),
        ],
        "impact": {"beneficiaires_aides": aides, "dons_redistribues": redistribues},
    }


def _tableau_beneficiaire(user):
    mine = DemandeAide.objects.filter(beneficiaire=user)
    return {
        "indicateurs": [
            _indicateur("mes_demandes", _("Mes demandes"), mine.count()),
            _indicateur("validees", _("Validées"), mine.filter(statut=S.VALIDE).count()),
            _indicateur("en_cours", _("En cours"), mine.filter(statut__in=(S.DON_TROUVE, S.EN_LIVRAISON)).count()),
            _indicateur("aides_recues", _("Aides reçues"), mine.filter(statut=S.RECU).count()),
        ],
        "graphiques": [
            _graphique("par_statut", _("Mes demandes par statut"),
                       _par_statut(mine.exclude(statut=S.CREE), S.choices),
                       vide=_("Vous n'avez pas encore fait de demande.")),
        ],
    }


def _tableau_association(user):
    from .previsions import prevoir_besoins
    from .demandes import demandes_en_attente
    from ._commun import association_verifiee

    stocks = list(Stock.objects.filter(association=user).order_by("nom"))
    recus = Don.objects.filter(
        reservations__association=user, reservations__statut=Reservation.Statut.CONFIRMEE,
        statut__in=(D.RECU, D.DISTRIBUE),
    ).distinct()
    suivies = DemandeAide.objects.filter(association=user).exclude(statut__in=(S.REFUSE, S.ANNULEE))
    en_attente = demandes_en_attente().count() if association_verifiee(user) else 0
    return {
        "indicateurs": [
            _indicateur("besoins_actifs", _("Besoins actifs"),
                        Besoin.objects.filter(association=user, statut=Besoin.Statut.ACTIF).count()),
            _indicateur("dons_recus", _("Dons reçus"), recus.count()),
            _indicateur("beneficiaires", _("Bénéficiaires accompagnés"),
                        suivies.values("beneficiaire").distinct().count()),
            _indicateur("stock", _("Articles en stock"), sum(s.quantite_actuelle for s in stocks)),
            _indicateur("demandes_en_attente", _("Demandes en attente"), en_attente),
            _indicateur("stocks_faibles", _("Stocks faibles"), sum(1 for s in stocks if s.est_faible)),
        ],
        "graphiques": [
            _graphique("niveau_stock", _("Niveau de stock"), [
                {"label": traduire_nom(s.nom), "value": s.quantite_actuelle, "alerte": s.est_faible} for s in stocks
            ], vide=_("Aucun article en stock pour le moment.")),
            # Chiffres agrégés de toute la plateforme : aucune donnée personnelle.
            categories_plus_demandees(),
        ],
        "previsions": prevoir_besoins(),
    }


def _tableau_logistique(user):
    mine = Mission.objects.filter(livreur=user)
    livrees = mine.filter(statut=M.LIVRE, date_livraison__gte=_depuis())
    return {
        "indicateurs": [
            _indicateur("missions", _("Mes missions"), mine.count()),
            _indicateur("terminees", _("Terminées"), mine.filter(statut=M.LIVRE).count()),
            _indicateur("en_cours", _("En cours"), mine.exclude(statut=M.LIVRE).count()),
            _indicateur("a_venir", _("À venir (disponibles)"), Mission.objects.filter(livreur__isnull=True).count()),
        ],
        "graphiques": [
            _graphique("livraisons_par_mois", _("Mes livraisons (6 derniers mois)"),
                       _par_mois(livrees.values_list("date_livraison", flat=True)), type_="colonnes"),
        ],
    }


def _tableau_admin(user):
    from .previsions import prevoir_besoins

    associations = Utilisateur.objects.filter(role=R.ASSOCIATION)
    chiffres = impact()
    return {
        "indicateurs": [
            _indicateur("utilisateurs", _("Utilisateurs"), Utilisateur.objects.count()),
            _indicateur("associations", _("Associations"), associations.count()),
            _indicateur("dons", _("Dons"), Don.objects.count()),
            _indicateur("besoins_actifs", _("Besoins actifs"), Besoin.objects.filter(statut=Besoin.Statut.ACTIF).count()),
            _indicateur("livraisons", _("Livraisons réalisées"), chiffres["livraisons"]),
            _indicateur("demandes_urgentes", _("Demandes urgentes"),
                        DemandeAide.objects.filter(priorite=Priorite.URGENTE,
                                                   statut__in=(S.EN_ATTENTE, S.VALIDE)).count()),
        ],
        "graphiques": [
            _graphique("activite", _("Dons publiés (6 derniers mois)"),
                       _par_mois(Don.objects.filter(date_publication__gte=_depuis())
                                 .values_list("date_publication", flat=True)), type_="colonnes"),
            _graphique("demandes_par_mois", _("Demandes d'aide (6 derniers mois)"),
                       _par_mois(DemandeAide.objects.filter(date_creation__gte=_depuis())
                                 .values_list("date_creation", flat=True)), type_="colonnes"),
            categories_plus_demandees(),
            _graphique("dons_par_statut", _("Dons par statut"), _par_statut(Don.objects.all(), D.choices)),
            _graphique("utilisateurs_par_role", _("Utilisateurs par rôle"), [
                {"label": label, "value": n}
                for code, label in R.choices
                if (n := Utilisateur.objects.filter(role=code).count())
            ]),
        ],
        "impact": chiffres,
        "previsions": prevoir_besoins(),
    }


_TABLEAUX = {
    R.DONATEUR: _tableau_donateur,
    R.BENEFICIAIRE: _tableau_beneficiaire,
    R.ASSOCIATION: _tableau_association,
    R.LOGISTIQUE: _tableau_logistique,
    R.ADMIN: _tableau_admin,
}


def tableau_de_bord(user):
    """Indicateurs et graphiques du tableau de bord, selon le rôle de l'utilisateur."""
    return _TABLEAUX[user.role](user)

