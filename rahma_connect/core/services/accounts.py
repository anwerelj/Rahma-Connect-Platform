"""Comptes utilisateurs : inscription et profils par rôle (BF1)."""

from django.db import transaction

from ..models import ProfilAssociation, ProfilBeneficiaire, ProfilDonateur, Utilisateur

_PROFILS = {
    Utilisateur.Role.DONATEUR: ProfilDonateur,
    Utilisateur.Role.ASSOCIATION: ProfilAssociation,
    Utilisateur.Role.BENEFICIAIRE: ProfilBeneficiaire,
}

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


@transaction.atomic
def inscrire_utilisateur(*, nom, email, password, role, telephone="", ville="", **extra):
    """Crée un compte et son profil. Le rôle administrateur est interdit ici."""
    if role not in dict(ROLES_INSCRIPTION):
        raise ValueError(f"Rôle d'inscription invalide : {role}")
    user = Utilisateur.objects.create_user(
        email=email, password=password, nom=nom, role=role,
        telephone=telephone, ville=ville, **extra,
    )
    assurer_profil(user)
    return user
