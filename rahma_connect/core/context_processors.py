from django.utils.translation import get_language, override
from django.utils.translation import gettext_lazy as _

from . import data as db

MENUS = {
    "donateur": [
        (_("Tableau de bord"), "dashboard"),
        (_("Mes dons"), "mes_dons"),
        (_("Publier un don"), "don_nouveau"),
        (_("Réservations"), "reservations"),
        (_("Impact"), "impact"),
        (_("Mon profil"), "profil"),
    ],
    "beneficiaire": [
        (_("Tableau de bord"), "dashboard"),
        (_("Nouvelle demande"), "demande_nouvelle"),
        (_("Mes demandes"), "mes_demandes"),
        (_("Scanner un QR code"), "scanner"),
        (_("Impact"), "impact"),
        (_("Mon profil"), "profil"),
    ],
    "association": [
        (_("Tableau de bord"), "dashboard"),
        (_("Demandes à valider"), "asso_demandes"),
        (_("Mes bénéficiaires"), "asso_beneficiaires"),
        (_("Besoins"), "asso_besoins"),
        (_("Dons disponibles"), "dons_liste"),
        (_("Stock"), "asso_stock"),
        (_("Collecte et distribution"), "asso_distribution"),
        (_("Scanner un QR code"), "scanner"),
        (_("Impact"), "impact"),
        (_("Mon profil"), "profil"),
    ],
    "logistique": [
        (_("Tableau de bord"), "dashboard"),
        (_("Missions"), "missions"),
        (_("Scanner un QR code"), "scanner"),
        (_("Impact"), "impact"),
        (_("Mon profil"), "profil"),
    ],
    "admin": [
        (_("Tableau de bord"), "dashboard"),
        (_("Utilisateurs"), "admin_utilisateurs"),
        (_("Associations"), "admin_associations"),
        (_("Catégories"), "admin_categories"),
        (_("Signalements"), "admin_signalements"),
        (_("Paramètres"), "admin_parametres"),
        (_("Impact"), "impact"),
        (_("Mon profil"), "profil"),
    ],
}

ADMIN_EXTRA = [
    (_("Demandes à valider"), "asso_demandes"),
    (_("Bénéficiaires"), "asso_beneficiaires"),
    (_("Dons disponibles"), "dons_liste"),
    (_("Livraisons"), "admin_livraisons"),
    (_("Stocks"), "admin_stock"),
]


# Textes affichés par static/core/js/app.js, qui les traduit avec t("texte français").
TEXTES_JS = [
    _("Aucune notification"),
    _("Ouvrir la notification :"),
    _("Passer en mode clair"),
    _("Passer en mode sombre"),
    _("Utiliser ma position"),
    _("Position enregistrée"),
    _("La géolocalisation n'est pas disponible : indiquez votre ville."),
    _("Recherche de votre position…"),
    _("Accès refusé : indiquez simplement votre ville."),
    _("Position introuvable : indiquez simplement votre ville."),
    _("Placez le QR code devant la caméra…"),
    _("Caméra indisponible : saisissez la référence du don."),
]


def _textes_js():
    """{texte français: traduction} pour la langue active (vide en français)."""
    if get_language() == "fr":
        return {}
    with override("fr"):
        cles = [str(texte) for texte in TEXTES_JS]
    return dict(zip(cles, map(str, TEXTES_JS)))


def rahma(request):
    user = getattr(request, "user", None)
    role = user.role if user is not None and user.is_authenticated else None

    ctx = {
        "role": role,
        "textes_js": _textes_js(),
    }

    if role:
        current_url_name = request.resolver_match.url_name if request.resolver_match else ""

        def build_menu(items):
            return [
                {
                    "label": label,
                    "url": name,
                    "active": name == current_url_name,
                }
                for label, name in items
            ]

        ctx["current_user"] = user
        ctx["role_label"] = db.ROLES[role]
        ctx["menu"] = build_menu(MENUS[role])
        ctx["menu_extra"] = build_menu(ADMIN_EXTRA) if role == "admin" else []
        notifications = user.notifications.all()[:10]
        ctx["notifications"] = notifications
        ctx["notifications_latest_id"] = notifications[0].pk if notifications else ""
        ctx["notifications_unread"] = user.notifications.filter(lue=False).count()

    return ctx
