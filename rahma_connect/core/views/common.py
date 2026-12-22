"""
Vues communes à tous les rôles.
Pages publiques et actions partagées.
"""

import re

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.http import Http404, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import get_language
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST
from django.views.i18n import set_language

from .. import ratelimit, services
from ..decorators import login_required, role_required
from ..forms import (
    LoginForm,
    MotDePasseOublieForm,
    ProfilForm,
    RegisterForm,
    ReinitialisationMotDePasseForm,
    SignalementForm,
)
from ..models import DemandeAide, Don, Mission, Notification, Stock, Utilisateur


def home(request):
    """Affiche la page d'accueil publique."""
    if request.user.is_authenticated:
        return redirect("dashboard")
    return render(request, "core/common/home.html")


def changer_langue(request):
    """Sélecteur de langue : cookie (vue de Django) et langue des notifications du compte."""
    reponse = set_language(request)
    if request.method == "POST" and request.user.is_authenticated:
        services.definir_langue(request.user, request.POST.get("language"))
    return reponse


def _accorder_langue(request, user, reponse):
    """
    À la connexion, le site et les notifications suivent la même langue : celle choisie sur ce
    navigateur, sinon celle du compte, sinon (jamais choisie) celle affichée.
    """
    if user.langue and settings.LANGUAGE_COOKIE_NAME not in request.COOKIES:
        reponse.set_cookie(
            settings.LANGUAGE_COOKIE_NAME, user.langue, max_age=settings.LANGUAGE_COOKIE_AGE,
            path=settings.LANGUAGE_COOKIE_PATH, domain=settings.LANGUAGE_COOKIE_DOMAIN,
            secure=settings.LANGUAGE_COOKIE_SECURE, httponly=settings.LANGUAGE_COOKIE_HTTPONLY,
            samesite=settings.LANGUAGE_COOKIE_SAMESITE,
        )
    else:
        services.definir_langue(user, get_language())
    return reponse


def login_view(request):
    """Page de connexion (session Django)."""
    if request.user.is_authenticated:
        return redirect("dashboard")
    form = LoginForm(request.POST or None)
    if request.method == "POST" and ratelimit.est_bloque(request, "login"):
        form.is_valid()
        form.add_error(None, ratelimit.MESSAGE)
        return render(request, "core/common/login.html", {"form": form}, status=429)
    if request.method == "POST" and form.is_valid():
        user = authenticate(
            request,
            username=form.cleaned_data["email"].strip().lower(),
            password=form.cleaned_data["mot_de_passe"],
        )
        if user is not None:
            ratelimit.reinitialiser(request, "login")
            login(request, user)
            target = request.GET.get("next", "")
            if not url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}):
                target = reverse("dashboard")
            return _accorder_langue(request, user, redirect(target))
        ratelimit.enregistrer_tentative(request, "login")  # seuls les échecs comptent
        form.add_error(None, _("Adresse e-mail ou mot de passe incorrect."))
    return render(request, "core/common/login.html", {"form": form})


def register_view(request):
    """Page d'inscription."""
    if request.user.is_authenticated:
        return redirect("dashboard")
    form = RegisterForm(request.POST or None)
    if request.method == "POST" and ratelimit.est_bloque(request, "register"):
        form.is_valid()
        form.add_error(None, ratelimit.MESSAGE)
        return render(request, "core/common/register.html", {"form": form}, status=429)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        profil = None
        if data["role"] == Utilisateur.Role.ASSOCIATION:
            profil = {
                "numero_enregistrement": data["numero_enregistrement"],
                "description": data["description"],
            }
        try:
            user = services.inscrire_utilisateur(
                nom=data["nom"],
                email=data["email"],
                telephone=data["telephone"],
                ville=data["ville"],
                role=data["role"],
                password=data["mot_de_passe"],
                profil=profil,
                langue=get_language(),
                **form.coordonnees(),
            )
        except services.ActionRefusee as exc:
            form.add_error(None, exc.message)
        else:
            ratelimit.enregistrer_tentative(request, "register")
            login(request, user, backend="django.contrib.auth.backends.ModelBackend")
            messages.success(request, _("Bienvenue %(nom)s !") % {"nom": data["nom"]})
            return redirect("dashboard")
    return render(request, "core/common/register.html", {"form": form})


def mot_de_passe_oublie(request):
    """Demande de réinitialisation de mot de passe avec envoi d'e-mail."""
    if request.user.is_authenticated:
        return redirect("dashboard")
    form = MotDePasseOublieForm(request.POST or None)
    if request.method == "POST" and ratelimit.est_bloque(request, "password_reset"):
        form.is_valid()
        form.add_error(None, ratelimit.MESSAGE)
        return render(request, "core/common/mot_de_passe_oublie.html", {"form": form}, status=429)
    if request.method == "POST" and form.is_valid():
        ratelimit.enregistrer_tentative(request, "password_reset")
        services.demander_reinitialisation(
            form.cleaned_data["email"],
            lambda uid, token: request.build_absolute_uri(
                reverse("reinitialiser_mot_de_passe", args=[uid, token])
            ),
        )
        # Même message que l'adresse existe ou non (pas d'énumération des comptes).
        messages.success(
            request,
            _("Si un compte actif correspond à cette adresse, un e-mail de réinitialisation vient d'être envoyé."),
        )
        return redirect("login")
    return render(request, "core/common/mot_de_passe_oublie.html", {"form": form})


def reinitialiser_mot_de_passe(request, uidb64, token):
    """Page de saisie du nouveau mot de passe (lien à usage unique reçu par e-mail)."""
    if request.user.is_authenticated:
        return redirect("dashboard")
    user = services.utilisateur_du_lien(uidb64, token)
    if user is None:
        messages.error(request, _("Ce lien de réinitialisation est invalide ou a expiré."))
        return redirect("mot_de_passe_oublie")

    form = ReinitialisationMotDePasseForm(request.POST or None, user=user)
    if request.method == "POST" and form.is_valid():
        try:
            services.reinitialiser_mot_de_passe(uidb64, token, form.cleaned_data["nouveau_mot_de_passe"])
        except services.ActionRefusee as exc:
            messages.error(request, exc.message)
            return redirect("mot_de_passe_oublie")
        messages.success(request, _("Votre mot de passe a été modifié. Vous pouvez maintenant vous connecter."))
        return redirect("login")

    return render(request, "core/common/mot_de_passe_reinit.html", {"form": form})


def logout_view(request):
    """Déconnexion."""
    logout(request)
    return redirect("home")


@login_required
def notifications_list(request):
    """Centre complet de notifications de l'utilisateur."""
    only_unread = request.GET.get("filtre") == "non-lues"
    items = request.user.notifications.all()
    if only_unread:
        items = items.filter(lue=False)
    return render(request, "core/common/notifications.html", {
        "items": items,
        "only_unread": only_unread,
        "unread_count": request.user.notifications.filter(lue=False).count(),
    })


@require_POST
@login_required
def notifications_mark_all_read(request):
    updated = request.user.notifications.filter(lue=False).update(lue=True)
    target = request.POST.get("next", "")
    if target and url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}):
        messages.success(request, _("Toutes les notifications ont été marquées comme lues."))
        return redirect(target)
    return JsonResponse({"updated": updated})


@require_POST
@login_required
def notification_mark_read(request, pk):
    notification = Notification.objects.filter(pk=pk, destinataire=request.user).first()
    if notification is None:
        return JsonResponse({"error": "Notification introuvable"}, status=404)
    notification.lue = True
    notification.save(update_fields=["lue"])
    return JsonResponse({"ok": True})


def _notification_context(user, lien):
    """Extrait les détails de l'objet lié (don, demande ou mission) si accessible."""
    if not lien:
        return {}
    m_don = re.match(r"^/dons/(\d+)/$", lien)
    if m_don:
        don = services.dons_visibles(user).filter(pk=int(m_don.group(1))).select_related("categorie", "donateur").first()
        return {"linked_don": don} if don else {}
    m_demande = re.match(r"^/demandes/(\d+)/$", lien)
    if m_demande:
        demande = services.demandes_visibles(user).filter(pk=int(m_demande.group(1))).select_related("categorie", "beneficiaire").first()
        return {"linked_demande": demande} if demande else {}
    m_mission = re.match(r"^/livraisons/(\d+)/$", lien)
    if m_mission and user.role in (Utilisateur.Role.LOGISTIQUE, Utilisateur.Role.ADMIN):
        mission = Mission.objects.filter(pk=int(m_mission.group(1))).select_related("don").first()
        return {"linked_mission": mission} if mission else {}
    return {}


@login_required
def notification_detail(request, pk):
    notification = Notification.objects.filter(pk=pk, destinataire=request.user).first()
    if notification is None:
        raise Http404("Notification introuvable")
    if not notification.lue:
        notification.lue = True
        notification.save(update_fields=["lue"])
    ctx = {"notification": notification}
    ctx.update(_notification_context(request.user, notification.lien))
    return render(request, "core/common/notification_detail.html", ctx)


@login_required
def notification_open(request, pk):
    notification = request.user.notifications.filter(pk=pk).first()
    if notification is None:
        raise Http404("Notification introuvable")
    if not notification.lue:
        notification.lue = True
        notification.save(update_fields=["lue"])
    if notification.lien and url_has_allowed_host_and_scheme(
        notification.lien, allowed_hosts={request.get_host()},
    ):
        return redirect(notification.lien)
    return redirect("notification_detail", pk=notification.pk)


@login_required
def notifications_status(request):
    notifications = request.user.notifications.all()[:10]
    unread = request.user.notifications.filter(lue=False).count()
    data = {
        "unread": unread,
        "latest_id": notifications[0].pk if notifications else None,
        "notifications": [
            {
                "id": notification.pk,
                "titre": notification.titre,
                "message": notification.message,
                "lien": notification.lien,
                "open_url": reverse("notification_open", args=[notification.pk]),
                "detail_url": reverse("notification_detail", args=[notification.pk]),
                "lue": notification.lue,
                "date": notification.date.isoformat(),
                "date_label": timezone.localtime(notification.date).strftime("%d/%m/%Y %H:%M"),
            }
            for notification in notifications
        ],
    }
    if request.user.role in (Utilisateur.Role.ASSOCIATION, Utilisateur.Role.ADMIN):
        data["pending_requests"] = (
            DemandeAide.objects.filter(statut=DemandeAide.Statut.EN_ATTENTE).count()
            if request.user.is_admin or services.association_verifiee(request.user)
            else 0
        )
    return JsonResponse(data)


@login_required
def dashboard(request):
    """Tableau de bord adapté au rôle de l'utilisateur (BF10)."""
    user = request.user
    role = user.role
    tableau = services.tableau_de_bord(user)
    ctx = {"stats": tableau["indicateurs"], "charts": tableau["graphiques"], "impact": tableau.get("impact"),
           "previsions": tableau.get("previsions")}

    if role == "donateur":
        ctx["recent"] = Don.objects.filter(donateur=user).select_related("categorie")[:5]

    elif role == "beneficiaire":
        ctx["recent"] = DemandeAide.objects.filter(beneficiaire=user).select_related("categorie", "beneficiaire")[:5]

    elif role == "association":
        association_verified = services.association_verifiee(user)
        ctx["association_verified"] = association_verified
        ctx["pending"] = (
            services.demandes_en_attente().select_related("categorie", "beneficiaire")[:5]
            if association_verified else DemandeAide.objects.none()
        )
        ctx["available"] = _avec_distance(
            services.dons_disponibles().select_related("categorie", "donateur")[:4], user,
        )

    elif role == "logistique":
        missions = Mission.objects.select_related("don")
        ctx["recent"] = missions.filter(livreur=user).exclude(statut=Mission.Statut.LIVRE)
        ctx["open_missions"] = missions.filter(livreur__isnull=True)

    elif role == "admin":
        ctx["urgent"] = DemandeAide.objects.filter(
            priorite="URGENTE", statut__in=("EN_ATTENTE", "VALIDE"),
        ).select_related("categorie", "beneficiaire")

    return render(request, f"core/{role}/dashboard.html", ctx)


@login_required
def impact(request):
    """Impact social de la plateforme (BF13) : chiffres agrégés, sans donnée personnelle."""
    chiffres = services.impact()
    return render(request, "core/common/impact.html", {
        "stats": services.indicateurs_impact(chiffres),
        "chart": services.graphique_impact(chiffres),
        "chiffres": chiffres,
    })


def _avec_distance(dons, user):
    """Ajoute à chaque don un attribut distance_km (par rapport à l'utilisateur)."""
    from ..services.geo import distance_entre
    dons = list(dons)
    for d in dons:
        d.distance_km = distance_entre(user, d)
    return dons


@login_required
def profil(request):
    """Page de profil — affichage et modification pour tous les rôles."""
    actor = request.user
    initial = {
        "nom": actor.nom,
        "email": actor.email,
        "telephone": actor.telephone,
        "ville": actor.ville,
        # Renvoyées telles quelles si l'utilisateur ne change pas de lieu (BF9).
        "latitude": actor.latitude,
        "longitude": actor.longitude,
    }
    profil_asso = None
    if actor.role == Utilisateur.Role.ASSOCIATION:
        profil_asso = services.assurer_profil(actor)
        initial["numero_enregistrement"] = profil_asso.numero_enregistrement
        initial["description"] = profil_asso.description
    form = ProfilForm(request.POST or None, user=actor, initial=initial)

    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        profil = None
        if profil_asso is not None:
            profil = {"numero_enregistrement": data["numero_enregistrement"], "description": data["description"]}
        try:
            services.mettre_a_jour_profil(
                actor, nom=data["nom"], email=data["email"],
                telephone=data["telephone"], ville=data["ville"], profil=profil,
                **form.coordonnees(),
            )
            if data.get("nouveau_mot_de_passe"):
                services.changer_mot_de_passe(actor, data["mot_de_passe_actuel"], data["nouveau_mot_de_passe"])
                update_session_auth_hash(request, actor)  # rester connecté après le changement
        except services.ActionRefusee as exc:
            form.add_error(None, exc.message)
        else:
            messages.success(request, _("Profil mis à jour avec succès."))
            return redirect("profil")

    return render(request, "core/common/profil.html", {"form": form, "profil_asso": profil_asso})


@login_required
def signalement_nouveau(request):
    """Permet à un utilisateur connecté de signaler un problème (don, demande ou général)."""
    don_id = request.GET.get("don") or request.POST.get("don")
    demande_id = request.GET.get("demande") or request.POST.get("demande")
    don = services.dons_visibles(request.user).filter(pk=don_id).first() if don_id and str(don_id).isdigit() else None
    demande = (
        services.demandes_visibles(request.user).filter(pk=demande_id).first()
        if demande_id and str(demande_id).isdigit() else None
    )

    form = SignalementForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            services.creer_signalement(
                request.user,
                motif=form.cleaned_data["motif"],
                description=form.cleaned_data["description"],
                don=don,
                demande=demande,
            )
        except services.ActionRefusee as exc:
            form.add_error(None, exc.message)
        else:
            messages.success(request, _("Votre signalement a été transmis à l'administration."))
            if don is not None:
                return redirect("don_detail", pk=don.pk)
            if demande is not None:
                return redirect("demande_detail", pk=demande.pk)
            return redirect("dashboard")

    return render(request, "core/common/signalement_form.html", {
        "form": form, "don": don, "demande": demande,
    })


# ---------------------------------------------------------------------------
# Point d'entrée unique des boutons d'action (partials/status_button.html).
# Chaque couple (kind, code) est traduit en appel à la couche services,
# qui vérifie les règles métier et les droits.
# ---------------------------------------------------------------------------

def _action(kind, code, pk, user, motif=""):
    if kind == "request":
        if code == "RECU":
            return services.confirmer_reception_demande(pk, user)
        if code == "ANNULEE":
            return services.annuler_demande(pk, user)
        return services.traiter_demande(pk, code, user, motif_refus=motif)
    if kind == "donation":
        if code == "RESERVE":
            return services.reserver_don(pk, user)
        return services.changer_statut_don(pk, code, user)
    if kind == "reservation":
        return services.repondre_reservation(pk, code, user)
    if kind == "mission" and code == "CREE":
        return services.creer_mission(pk, user)
    if kind == "need":
        return services.changer_statut_besoin(pk, code, user)
    if kind == "delivery":
        return services.avancer_mission(pk, code, user)
    raise services.ActionRefusee()


@role_required("logistique", "association", "beneficiaire")
def scanner(request):
    """Confirme la collecte ou la livraison d'un don : QR code scanné ou référence saisie (BF11)."""
    code = request.POST.get("code", "").strip()
    erreur = ""
    if request.method == "POST":
        try:
            resultat = services.confirmer_par_code(code, request.user)
        except services.ActionRefusee as exc:
            erreur = exc.message
        else:
            messages.success(request, f"{resultat['message']} {resultat['don'].titre} ({resultat['don'].ref})")
            if request.user.role == "logistique":
                return redirect("mission_detail", pk=resultat["mission"].pk)
            if request.user.role == "beneficiaire":
                return redirect("demande_detail", pk=resultat["demande"].pk)
            return redirect("don_detail", pk=resultat["don"].pk)
    return render(request, "core/common/scanner.html", {"code": code, "erreur": erreur})


@require_POST
@login_required
def change_status(request):
    kind = request.POST.get("kind", "")
    code = request.POST.get("code", "")
    try:
        pk = int(request.POST.get("pk", ""))
    except ValueError:
        raise Http404("Identifiant invalide")

    try:
        _action(kind, code, pk, request.user, motif=request.POST.get("motif_refus", ""))
    except services.Introuvable:
        raise Http404("Élément introuvable")
    except services.ActionRefusee as e:
        messages.error(request, e.message)
    else:
        messages.success(request, _("Statut mis à jour."))

    target = request.POST.get("next", "/")
    if not url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}):
        target = "/"
    return redirect(target)
