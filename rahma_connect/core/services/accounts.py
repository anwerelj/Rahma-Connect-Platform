"""
Comptes utilisateurs (BF1) : inscription, profils par rôle, mot de passe.

Utilisé à l'identique par les vues web (session) et l'API mobile (JWT).
"""

from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.tokens import default_token_generator
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from django.utils.translation import gettext as _
from django.utils.translation import override

from ..models import ProfilAssociation, ProfilBeneficiaire, ProfilDonateur, Utilisateur
from .errors import ActionRefusee
from .tracking import ecrire_a, langue_de

_PROFILS = {
    Utilisateur.Role.DONATEUR: ProfilDonateur,
    Utilisateur.Role.ASSOCIATION: ProfilAssociation,
    Utilisateur.Role.BENEFICIAIRE: ProfilBeneficiaire,
}

# Champs du profil de rôle que l'utilisateur peut modifier lui-même.
# (statut_verification d'une association, par exemple, reste réservé à l'admin.)
CHAMPS_PROFIL_MODIFIABLES = {
    Utilisateur.Role.DONATEUR: ("type_donateur",),
    Utilisateur.Role.ASSOCIATION: ("numero_enregistrement", "description"),
    Utilisateur.Role.BENEFICIAIRE: ("taille_foyer", "situation"),
}

# Champs du compte modifiables depuis "Mon profil" (jamais le rôle ni is_active).
CHAMPS_COMPTE_MODIFIABLES = ("nom", "email", "telephone", "ville", "adresse", "latitude", "longitude", "langue")

ROLES_INSCRIPTION = [
    (value, label) for value, label in Utilisateur.Role.choices if value != Utilisateur.Role.ADMIN
]


def assurer_profil(user):
    """Crée le profil correspondant au rôle s'il n'existe pas encore."""
    modele = _PROFILS.get(user.role)
    if modele is None:
        return None
    profil, _ = modele.objects.get_or_create(utilisateur=user)
    return profil


def email_disponible(email, sauf=None):
    qs = Utilisateur.objects.filter(email__iexact=email.strip())
    if sauf is not None:
        qs = qs.exclude(pk=sauf.pk)
    return not qs.exists()


# ---------------------------------------------------------------------------
# Inscription et profil
# ---------------------------------------------------------------------------

@transaction.atomic
def inscrire_utilisateur(*, nom, email, password, role, telephone="", ville="", profil=None, **extra):
    """Crée un compte et son profil. Le rôle administrateur est interdit ici.

    `profil` : champs facultatifs du profil de rôle (ex. {"type_donateur": "restaurant"}).
    Lève ValidationError si le mot de passe ne respecte pas AUTH_PASSWORD_VALIDATORS.
    """
    if role not in dict(ROLES_INSCRIPTION):
        raise ActionRefusee(f"Rôle d'inscription invalide : {role}")
    email = email.strip().lower()
    if not email_disponible(email):
        raise ActionRefusee(_("Cette adresse e-mail est déjà utilisée."))
    validate_password(password, Utilisateur(email=email, nom=nom))

    user = Utilisateur.objects.create_user(
        email=email, password=password, nom=nom, role=role,
        telephone=telephone, ville=ville, **extra,
    )
    assurer_profil(user)
    if profil:
        _maj_profil_role(user, profil)
    return user


@transaction.atomic
def mettre_a_jour_profil(user, *, profil=None, **champs):
    """Met à jour le compte (champs autorisés uniquement) et le profil de rôle."""
    inconnus = set(champs) - set(CHAMPS_COMPTE_MODIFIABLES)
    if inconnus:
        raise ActionRefusee(f"Champ(s) non modifiable(s) : {', '.join(sorted(inconnus))}")
    if "email" in champs:
        champs["email"] = champs["email"].strip().lower()
        if not email_disponible(champs["email"], sauf=user):
            raise ActionRefusee(_("Cette adresse e-mail est déjà utilisée."))
    for nom, valeur in champs.items():
        setattr(user, nom, valeur)
    if champs:
        user.save(update_fields=list(champs))
    if profil:
        _maj_profil_role(user, profil)
    return user


def _maj_profil_role(user, donnees):
    autorises = CHAMPS_PROFIL_MODIFIABLES.get(user.role, ())
    inconnus = set(donnees) - set(autorises)
    if inconnus:
        raise ActionRefusee(f"Champ(s) de profil non modifiable(s) : {', '.join(sorted(inconnus))}")
    profil = assurer_profil(user)
    for nom, valeur in donnees.items():
        setattr(profil, nom, valeur)
    try:
        profil.full_clean(exclude=["utilisateur", "association", "verifiee_par"])
    except ValidationError as exc:
        raise ActionRefusee(" ".join(exc.messages)) from exc
    profil.save()
    return profil


def definir_langue(user, langue):
    """Langue des notifications et des e-mails (BF12). Une langue inconnue est ignorée."""
    if langue in Utilisateur.Langue.values and langue != user.langue:
        user.langue = langue
        user.save(update_fields=["langue"])


# ---------------------------------------------------------------------------
# Mot de passe
# ---------------------------------------------------------------------------

def revoquer_jetons(user):
    """Révoque tous les refresh tokens JWT de l'utilisateur (app mobile)."""
    from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

    for jeton in OutstandingToken.objects.filter(user=user).exclude(blacklistedtoken__isnull=False):
        BlacklistedToken.objects.get_or_create(token=jeton)


def _definir_mot_de_passe(user, nouveau):
    validate_password(nouveau, user)
    user.set_password(nouveau)
    user.save(update_fields=["password"])
    revoquer_jetons(user)


def changer_mot_de_passe(user, actuel, nouveau):
    """Changement de mot de passe par l'utilisateur connecté.

    Lève ActionRefusee si le mot de passe actuel est faux, ValidationError si le
    nouveau est trop faible. Les sessions JWT existantes sont révoquées.
    """
    if not user.check_password(actuel):
        raise ActionRefusee(_("Mot de passe actuel incorrect."))
    _definir_mot_de_passe(user, nouveau)


def demander_reinitialisation(email, construire_lien):
    """Envoie un lien de réinitialisation si un compte actif existe.

    Ne révèle jamais si l'adresse existe (même comportement dans tous les cas).
    `construire_lien(uid, token)` renvoie l'URL absolue de la page de saisie.
    Le jeton devient invalide dès que le mot de passe change (usage unique) et
    expire après PASSWORD_RESET_TIMEOUT.
    """
    user = Utilisateur.objects.filter(email__iexact=email.strip(), is_active=True).first()
    if user is None:
        return
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = default_token_generator.make_token(user)
    with override(langue_de(user)):
        ecrire_a(user, _("Réinitialisation de votre mot de passe"), "\n\n".join((
            f"{_('Cliquez sur ce lien pour réinitialiser votre mot de passe :')}\n{construire_lien(uid, token)}",
            _("Ce lien ne fonctionne qu'une seule fois. Si vous n'êtes pas à l'origine de cette demande, "
              "ignorez cet e-mail."),
        )))


def utilisateur_du_lien(uidb64, token):
    """Renvoie l'utilisateur si le lien de réinitialisation est valide, sinon None."""
    try:
        user = Utilisateur.objects.get(pk=force_str(urlsafe_base64_decode(uidb64)), is_active=True)
    except (TypeError, ValueError, OverflowError, Utilisateur.DoesNotExist):
        return None
    return user if default_token_generator.check_token(user, token) else None


def reinitialiser_mot_de_passe(uidb64, token, nouveau):
    """Définit le nouveau mot de passe à partir d'un lien reçu par e-mail."""
    user = utilisateur_du_lien(uidb64, token)
    if user is None:
        raise ActionRefusee(_("Ce lien de réinitialisation est invalide ou a expiré."))
    _definir_mot_de_passe(user, nouveau)
    return user
