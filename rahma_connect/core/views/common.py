"""
Vues communes à tous les rôles.
Pages publiques et actions partagées.
"""

from django.contrib import messages
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.core import signing
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .. import services
from ..decorators import login_required
from ..forms import (
    LoginForm,
    MotDePasseOublieForm,
    ProfilForm,
    RegisterForm,
    ReinitialisationMotDePasseForm,
)
from ..models import DemandeAide, Don, Mission, Stock, Utilisateur
from ..services.tracking import envoyer_email


def home(request):
    """Redirige vers le dashboard si connecté, sinon vers la page de connexion."""
    if request.user.is_authenticated:
        return redirect("dashboard")
    return redirect("login")


def login_view(request):
    """Page de connexion (session Django)."""
    if request.user.is_authenticated:
        return redirect("dashboard")
    form = LoginForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = authenticate(
            request,
            username=form.cleaned_data["email"].strip().lower(),
            password=form.cleaned_data["mot_de_passe"],
        )
        if user is not None:
            login(request, user)
            target = request.GET.get("next", "")
            if not url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}):
                target = reverse("dashboard")
            return redirect(target)
        form.add_error(None, "Adresse e-mail ou mot de passe incorrect.")
    return render(request, "core/common/login.html", {"form": form})


def register_view(request):
    """Page d'inscription."""
    form = RegisterForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        user = services.inscrire_utilisateur(
            nom=data["nom"],
            email=data["email"],
            telephone=data["telephone"],
            role=data["role"],
            password=data["mot_de_passe"],
        )
        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        messages.success(request, f"Bienvenue {data['nom']} !")
        return redirect("dashboard")
    return render(request, "core/common/register.html", {"form": form})


def mot_de_passe_oublie(request):
    """Demande de réinitialisation de mot de passe avec envoi d'e-mail."""
    if request.user.is_authenticated:
        return redirect("dashboard")
    form = MotDePasseOublieForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        email = form.cleaned_data["email"]
        user = Utilisateur.objects.get(email__iexact=email, is_active=True)
        # Token signé avec horodatage (valide 24 heures)
        token = signing.dumps({"email": user.email}, salt="pwd-reset")
        lien = request.build_absolute_uri(reverse("reinitialiser_mot_de_passe", args=[token]))
        envoyer_email(
            "[Rahma Connect] Réinitialisation de votre mot de passe",
            f"Bonjour {user.nom},\n\n"
            f"Cliquez sur ce lien pour réinitialiser votre mot de passe (valable 24h) :\n{lien}\n\n"
            f"Si vous n'êtes pas à l'origine de cette demande, ignorez cet e-mail.\n\n"
            f"Cordialement,\nL'équipe Rahma Connect",
            [user.email],
        )
        messages.success(request, "Un e-mail de réinitialisation vous a été envoyé.")
        return redirect("login")
    return render(request, "core/common/mot_de_passe_oublie.html", {"form": form})


def reinitialiser_mot_de_passe(request, token):
    """Page de saisie du nouveau mot de passe après validation du token reçu."""
    if request.user.is_authenticated:
        return redirect("dashboard")
    try:
        data = signing.loads(token, salt="pwd-reset", max_age=86400)
        user = Utilisateur.objects.get(email__iexact=data.get("email"), is_active=True)
    except (signing.BadSignature, signing.SignatureExpired, Utilisateur.DoesNotExist):
        messages.error(request, "Ce lien de réinitialisation est invalide ou a expiré.")
        return redirect("mot_de_passe_oublie")

    form = ReinitialisationMotDePasseForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user.set_password(form.cleaned_data["nouveau_mot_de_passe"])
        user.save(update_fields=["password"])
        messages.success(request, "Votre mot de passe a été modifié. Vous pouvez maintenant vous connecter.")
        return redirect("login")

    return render(request, "core/common/mot_de_passe_reinit.html", {"form": form})


def logout_view(request):
    """Déconnexion."""
    logout(request)
    return redirect("home")


@login_required
def dashboard(request):
    """Tableau de bord adapté au rôle de l'utilisateur."""
    user = request.user
    role = user.role
    ctx = {}

    if role == "donateur":
        mine = Don.objects.filter(donateur=user)
        ctx["stats"] = [
            {"label": "Mes dons", "value": mine.count()},
            {"label": "Dons distribués", "value": mine.filter(statut=Don.Statut.DISTRIBUE).count()},
        ]
        ctx["recent"] = mine.select_related("categorie")[:5]

    elif role == "beneficiaire":
        mine = DemandeAide.objects.filter(beneficiaire=user)
        ctx["stats"] = [
            {"label": "Mes demandes", "value": mine.count()},
            {"label": "Aides reçues", "value": mine.filter(statut=DemandeAide.Statut.RECU).count()},
        ]
        ctx["recent"] = mine.select_related("categorie", "beneficiaire")[:5]

    elif role == "association":
        pending = DemandeAide.objects.filter(statut=DemandeAide.Statut.EN_ATTENTE).select_related("categorie", "beneficiaire")
        stocks = Stock.objects.filter(association=user)
        ctx["stats"] = [
            {"label": "Demandes en attente", "value": pending.count()},
            {"label": "Stocks faibles", "value": sum(1 for s in stocks if s.est_faible)},
        ]
        ctx["pending"] = pending
        ctx["available"] = _avec_distance(
            Don.objects.filter(statut=Don.Statut.DISPONIBLE).select_related("categorie", "donateur")[:4], user,
        )

    elif role == "logistique":
        missions = Mission.objects.select_related("don")
        mine = missions.filter(livreur=user)
        ctx["stats"] = [
            {"label": "Mes missions", "value": mine.count()},
            {"label": "Terminées", "value": mine.filter(statut=Mission.Statut.LIVRE).count()},
        ]
        ctx["recent"] = mine.exclude(statut=Mission.Statut.LIVRE)
        ctx["open_missions"] = missions.filter(livreur__isnull=True)

    elif role == "admin":
        ctx["stats"] = [
            {"label": "Utilisateurs", "value": Utilisateur.objects.count()},
            {"label": "Demandes en attente", "value": DemandeAide.objects.filter(statut=DemandeAide.Statut.EN_ATTENTE).count()},
        ]
        ctx["urgent"] = DemandeAide.objects.filter(
            priorite="URGENTE", statut__in=("EN_ATTENTE", "VALIDE"),
        ).select_related("categorie", "beneficiaire")

    return render(request, f"core/{role}/dashboard.html", ctx)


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
    }
    form = ProfilForm(request.POST or None, user=actor, initial=initial)

    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        actor.nom = data["nom"]
        actor.email = data["email"]
        actor.telephone = data["telephone"]
        actor.ville = data["ville"]
        fields = ["nom", "email", "telephone", "ville"]
        if data.get("nouveau_mot_de_passe"):
            actor.set_password(data["nouveau_mot_de_passe"])
            fields.append("password")
        actor.save(update_fields=fields)
        if "password" in fields:
            update_session_auth_hash(request, actor)  # rester connecté après le changement
        messages.success(request, "Profil mis à jour avec succès.")
        return redirect("profil")

    return render(request, "core/common/profil.html", {"form": form})


# ---------------------------------------------------------------------------
# Point d'entrée unique des boutons d'action (partials/status_button.html).
# Chaque couple (kind, code) est traduit en appel à la couche services,
# qui vérifie les règles métier et les droits.
# ---------------------------------------------------------------------------

def _action(kind, code, pk, user):
    if kind == "request":
        if code == "RECU":
            return services.confirmer_reception_demande(pk, user)
        return services.traiter_demande(pk, code, user)
    if kind == "donation":
        if code == "RESERVE":
            return services.reserver_don(pk, user)
        return services.changer_statut_don(pk, code, user)
    if kind == "reservation":
        return services.repondre_reservation(pk, code, user)
    if kind == "mission" and code == "CREE":
        return services.creer_mission(pk, user)
    if kind == "delivery":
        return services.avancer_mission(pk, code, user)
    raise services.ActionRefusee()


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
        _action(kind, code, pk, request.user)
    except services.Introuvable:
        raise Http404("Élément introuvable")
    except services.ActionRefusee as e:
        messages.error(request, e.message)
    else:
        messages.success(request, "Statut mis à jour.")

    target = request.POST.get("next", "/")
    if not url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}):
        target = "/"
    return redirect(target)
