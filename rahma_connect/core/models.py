"""
Modèle de données de Rahma Connect.

Organisation :
- Utilisateur (modèle d'authentification Django, connexion par e-mail + rôle)
  et un profil par rôle (ProfilDonateur, ProfilAssociation, ProfilBeneficiaire).
  Le partenaire logistique est un Utilisateur de rôle "logistique", sans classe
  séparée (cahier des charges, §9.7).
- Catégories, dons, demandes d'aide, besoins, réservations, stock, missions.
- Entités de support : historique des statuts, notifications, signalements.

Les règles métier (transitions de statut, réservations, etc.) ne sont PAS ici :
elles sont dans core/services/ pour être partagées entre le web et l'API.
"""

from django.conf import settings
from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.db import models
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


def _chemin_photo_don(instance, filename):
    """Nom de fichier aléatoire : on n'utilise jamais le nom envoyé par l'utilisateur."""
    import uuid
    return f"dons/{timezone.now():%Y/%m}/{uuid.uuid4().hex}.jpg"


def _coord_field():
    return models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)


# ---------------------------------------------------------------------------
# Utilisateurs et profils
# ---------------------------------------------------------------------------

class UtilisateurManager(BaseUserManager):
    use_in_migrations = True

    def _create_user(self, email, password, **extra):
        if not email:
            raise ValueError("L'adresse e-mail est obligatoire.")
        email = self.normalize_email(email).lower()
        user = self.model(email=email, **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email, password=None, **extra):
        extra.setdefault("is_staff", False)
        extra.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra)

    def create_superuser(self, email, password=None, **extra):
        extra.setdefault("role", Utilisateur.Role.ADMIN)
        extra.setdefault("is_staff", True)
        extra.setdefault("is_superuser", True)
        if extra["role"] != Utilisateur.Role.ADMIN:
            raise ValueError("Un super-utilisateur doit avoir le rôle administrateur.")
        return self._create_user(email, password, **extra)


class Utilisateur(AbstractBaseUser, PermissionsMixin):
    class Role(models.TextChoices):
        DONATEUR = "donateur", _("Donateur")
        ASSOCIATION = "association", _("Association")
        BENEFICIAIRE = "beneficiaire", _("Bénéficiaire")
        LOGISTIQUE = "logistique", _("Partenaire logistique")
        ADMIN = "admin", _("Administrateur")

    class Langue(models.TextChoices):
        FR = "fr", "Français"
        AR = "ar", "العربية"

    email = models.EmailField("adresse e-mail", unique=True)
    nom = models.CharField(max_length=100)
    telephone = models.CharField(max_length=20, blank=True)
    role = models.CharField(max_length=20, choices=Role.choices)
    # Langue des notifications et des e-mails (BF12). Vide = jamais choisie : français.
    langue = models.CharField(max_length=2, choices=Langue.choices, blank=True, default="")

    # Localisation (BF9) : utile pour tous les rôles (dons, associations,
    # partenaire logistique le plus proche...).
    ville = models.CharField(max_length=80, blank=True)
    adresse = models.CharField(max_length=200, blank=True)
    latitude = _coord_field()
    longitude = _coord_field()

    is_active = models.BooleanField("actif", default=True)  # False = compte bloqué
    is_staff = models.BooleanField(default=False)            # accès à /django-admin/
    date_joined = models.DateTimeField(default=timezone.now)

    objects = UtilisateurManager()

    USERNAME_FIELD = "email"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS = ["nom"]

    class Meta:
        verbose_name = "utilisateur"
        ordering = ["nom"]

    def __str__(self):
        return f"{self.nom} ({self.get_role_display()})"

    @property
    def is_admin(self):
        return self.role == self.Role.ADMIN

    def has_role(self, *roles):
        """L'administrateur hérite des droits de tous les rôles (§2.5)."""
        return self.is_admin or self.role in roles


class ProfilDonateur(models.Model):
    class Type(models.TextChoices):
        PARTICULIER = "particulier", _("Particulier")
        RESTAURANT = "restaurant", _("Restaurant")
        SUPERMARCHE = "supermarche", _("Supermarché")
        ENTREPRISE = "entreprise", _("Entreprise")
        ECOLE = "ecole", _("École")
        MAGASIN = "magasin", _("Magasin")
        ORGANISATION = "organisation", _("Organisation")

    utilisateur = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profil_donateur")
    type_donateur = models.CharField(max_length=20, choices=Type.choices, default=Type.PARTICULIER)

    def __str__(self):
        return f"Profil donateur — {self.utilisateur.nom}"


class ProfilAssociation(models.Model):
    class Verification(models.TextChoices):
        EN_ATTENTE = "EN_ATTENTE", _("En attente de vérification")
        VERIFIEE = "VERIFIEE", _("Vérifiée")
        REFUSEE = "REFUSEE", _("Refusée")

    utilisateur = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profil_association")
    numero_enregistrement = models.CharField(max_length=50, blank=True)
    description = models.TextField(blank=True)
    statut_verification = models.CharField(max_length=20, choices=Verification.choices, default=Verification.EN_ATTENTE)
    verifiee_par = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )
    date_verification = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"Profil association — {self.utilisateur.nom}"

    @property
    def est_verifiee(self):
        return self.statut_verification == self.Verification.VERIFIEE


class ProfilBeneficiaire(models.Model):
    utilisateur = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profil_beneficiaire")
    # Association qui suit ce bénéficiaire ("Gérer ses bénéficiaires", §2.2).
    association = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="beneficiaires_suivis", limit_choices_to={"role": "association"},
    )
    taille_foyer = models.PositiveSmallIntegerField(default=1)
    situation = models.TextField(blank=True)

    def __str__(self):
        return f"Profil bénéficiaire — {self.utilisateur.nom}"


# ---------------------------------------------------------------------------
# Catalogue
# ---------------------------------------------------------------------------

class Categorie(models.Model):
    nom = models.CharField(max_length=80, unique=True)
    description = models.CharField(max_length=200, blank=True)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["nom"]

    def __str__(self):
        return self.nom


# ---------------------------------------------------------------------------
# Dons
# ---------------------------------------------------------------------------

class Don(models.Model):
    class Etat(models.TextChoices):
        NEUF = "Neuf", _("Neuf")
        TRES_BON = "Très bon", _("Très bon état")
        BON = "Bon", _("Bon état")
        USAGE = "Usagé", _("Usagé")
        FRAIS = "Frais", _("Frais (alimentaire)")
        EMBALLE = "Emballé", _("Emballé (alimentaire)")

    class Statut(models.TextChoices):
        DISPONIBLE = "DISPONIBLE", _("Disponible")
        RESERVE = "RESERVE", _("Réservé")
        COLLECTE = "COLLECTE", _("Collecté")
        RECU = "RECU", _("Reçu")
        DISTRIBUE = "DISTRIBUE", _("Distribué")
        ANNULE = "ANNULE", _("Annulé")

    # Identifiant unique lisible, ex. RAHMA-DON-2026-0052 (BF11). Généré à la création.
    ref = models.CharField(max_length=30, unique=True, null=True, blank=True, editable=False)
    titre = models.CharField(max_length=80)
    categorie = models.ForeignKey(Categorie, on_delete=models.PROTECT, related_name="dons")
    description = models.TextField()
    quantite = models.PositiveIntegerField()
    etat = models.CharField(max_length=20, choices=Etat.choices)
    localisation = models.CharField(max_length=120)
    distance_km = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True)
    latitude = _coord_field()
    longitude = _coord_field()
    # Photo facultative, ré-encodée en JPEG par services.photos (métadonnées EXIF/GPS supprimées).
    photo = models.ImageField(upload_to=_chemin_photo_don, blank=True)
    statut = models.CharField(max_length=20, choices=Statut.choices, default=Statut.DISPONIBLE)
    donateur = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="dons")
    date_publication = models.DateTimeField(default=timezone.now)
    date_limite = models.DateField(null=True, blank=True)
    date_modification = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-date_publication", "-pk"]
        indexes = [models.Index(fields=["statut", "categorie"])]

    def __str__(self):
        return f"{self.ref or 'DON'} — {self.titre}"

    @property
    def est_expire(self):
        """Date limite dépassée (le don n'est alors plus proposé aux associations)."""
        return self.date_limite is not None and self.date_limite < timezone.localdate()

    def save(self, *args, **kwargs):
        creating = self.pk is None
        super().save(*args, **kwargs)
        if creating and not self.ref:
            year = self.date_publication.year if self.date_publication else timezone.now().year
            self.ref = f"RAHMA-DON-{year}-{self.pk:04d}"
            type(self).objects.filter(pk=self.pk).update(ref=self.ref)


# ---------------------------------------------------------------------------
# Demandes d'aide et besoins
# ---------------------------------------------------------------------------

class Priorite(models.TextChoices):
    FAIBLE = "FAIBLE", _("Faible")
    MOYENNE = "MOYENNE", _("Moyenne")
    ELEVEE = "ELEVEE", _("Élevée")
    URGENTE = "URGENTE", _("Urgente")


class DemandeAide(models.Model):
    class Statut(models.TextChoices):
        CREE = "CREE", _("Créée")
        EN_ATTENTE = "EN_ATTENTE", _("En attente de validation")
        VALIDE = "VALIDE", _("Validée")
        REFUSE = "REFUSE", _("Refusée")
        DON_TROUVE = "DON_TROUVE", _("Don trouvé")
        EN_LIVRAISON = "EN_LIVRAISON", _("Livraison en cours")
        RECU = "RECU", _("Reçue")
        ANNULEE = "ANNULEE", _("Annulée par le bénéficiaire")

    beneficiaire = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="demandes")
    categorie = models.ForeignKey(Categorie, on_delete=models.PROTECT, related_name="demandes")
    titre = models.CharField(max_length=80)
    description = models.TextField()
    quantite = models.PositiveIntegerField()
    motif = models.CharField(max_length=200)
    priorite = models.CharField(max_length=10, choices=Priorite.choices, default=Priorite.MOYENNE)
    localisation = models.CharField(max_length=120)
    latitude = _coord_field()
    longitude = _coord_field()
    statut = models.CharField(max_length=20, choices=Statut.choices, default=Statut.CREE)
    date_creation = models.DateTimeField(default=timezone.now)

    # Association qui a examiné la demande (validée ou refusée).
    association = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="demandes_traitees", limit_choices_to={"role": "association"},
    )
    date_traitement = models.DateTimeField(null=True, blank=True)
    motif_refus = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-date_creation", "-pk"]
        indexes = [models.Index(fields=["statut", "categorie"])]

    def __str__(self):
        return f"Demande #{self.pk} — {self.titre}"


class Besoin(models.Model):
    class Statut(models.TextChoices):
        ACTIF = "ACTIF", _("Actif")
        SATISFAIT = "SATISFAIT", _("Satisfait")
        ANNULE = "ANNULE", _("Annulé")

    association = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="besoins",
        limit_choices_to={"role": "association"}, null=True,
    )
    categorie = models.ForeignKey(Categorie, on_delete=models.PROTECT, related_name="besoins")
    description = models.CharField(max_length=200)
    quantite = models.PositiveIntegerField()
    priorite = models.CharField(max_length=10, choices=Priorite.choices, default=Priorite.MOYENNE)
    localisation = models.CharField(max_length=120)
    statut = models.CharField(max_length=20, choices=Statut.choices, default=Statut.ACTIF)
    # Facultatif : besoin ouvert pour répondre à une demande validée.
    demande = models.ForeignKey(DemandeAide, on_delete=models.SET_NULL, null=True, blank=True, related_name="besoins")
    date_creation = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-date_creation", "-pk"]

    def __str__(self):
        return f"Besoin #{self.pk} — {self.description[:40]}"


# ---------------------------------------------------------------------------
# Réservations
# ---------------------------------------------------------------------------

class Reservation(models.Model):
    class Statut(models.TextChoices):
        EN_ATTENTE = "EN_ATTENTE", _("En attente")
        CONFIRMEE = "CONFIRMEE", _("Confirmée")
        REFUSEE = "REFUSEE", _("Refusée")
        ANNULEE = "ANNULEE", _("Annulée")

    ACTIVES = (Statut.EN_ATTENTE, Statut.CONFIRMEE)

    don = models.ForeignKey(Don, on_delete=models.CASCADE, related_name="reservations")
    association = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reservations",
        limit_choices_to={"role": "association"},
    )
    # Ce que la réservation sert à couvrir (une demande et/ou un besoin).
    demande = models.ForeignKey(DemandeAide, on_delete=models.SET_NULL, null=True, blank=True, related_name="reservations")
    besoin = models.ForeignKey(Besoin, on_delete=models.SET_NULL, null=True, blank=True, related_name="reservations")
    quantite = models.PositiveIntegerField()
    statut = models.CharField(max_length=20, choices=Statut.choices, default=Statut.EN_ATTENTE)
    date_creation = models.DateTimeField(default=timezone.now)
    date_reponse = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-date_creation", "-pk"]
        constraints = [
            # Règle de gestion §6.1 : un don ne peut avoir qu'une réservation active.
            models.UniqueConstraint(
                fields=["don"],
                condition=Q(statut__in=["EN_ATTENTE", "CONFIRMEE"]),
                name="une_reservation_active_par_don",
            ),
        ]

    def __str__(self):
        return f"Réservation du don #{self.don_id} — {self.get_statut_display()}"


# ---------------------------------------------------------------------------
# Stock des associations
# ---------------------------------------------------------------------------

class Stock(models.Model):
    association = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="stocks",
        limit_choices_to={"role": "association"}, null=True,
    )
    nom = models.CharField(max_length=80)
    categorie = models.ForeignKey(Categorie, on_delete=models.PROTECT, related_name="stocks")
    quantite_actuelle = models.PositiveIntegerField(default=0)
    stock_min = models.PositiveIntegerField(default=0)
    stock_max = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["nom"]
        constraints = [
            models.UniqueConstraint(fields=["association", "nom"], name="stock_unique_par_association"),
        ]

    def __str__(self):
        return self.nom

    @property
    def est_faible(self):
        return self.quantite_actuelle < self.stock_min


class MouvementStock(models.Model):
    class Type(models.TextChoices):
        ENTREE = "ENTREE", _("Entrée (réception)")
        SORTIE = "SORTIE", _("Sortie (distribution)")
        AJUSTEMENT = "AJUSTEMENT", _("Ajustement")

    stock = models.ForeignKey(Stock, on_delete=models.CASCADE, related_name="mouvements")
    type = models.CharField(max_length=20, choices=Type.choices)
    quantite = models.IntegerField()
    don = models.ForeignKey(Don, on_delete=models.SET_NULL, null=True, blank=True, related_name="mouvements_stock")
    demande = models.ForeignKey(DemandeAide, on_delete=models.SET_NULL, null=True, blank=True, related_name="mouvements_stock")
    auteur = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    date = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-date", "-pk"]

    def __str__(self):
        return f"{self.get_type_display()} {self.quantite} — {self.stock.nom}"


# ---------------------------------------------------------------------------
# Livraisons
# ---------------------------------------------------------------------------

class Mission(models.Model):
    class Statut(models.TextChoices):
        CREE = "CREE", _("Créée")
        ACCEPTE = "ACCEPTE", _("Acceptée")
        EN_ROUTE = "EN_ROUTE", _("En route")
        RECUPERE = "RECUPERE", _("Don récupéré")
        EN_LIVRAISON = "EN_LIVRAISON", _("En livraison")
        LIVRE = "LIVRE", _("Livré")

    don = models.ForeignKey(Don, on_delete=models.CASCADE, related_name="missions")
    reservation = models.ForeignKey(Reservation, on_delete=models.SET_NULL, null=True, blank=True, related_name="missions")
    association = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="missions_recues",
        limit_choices_to={"role": "association"}, null=True,
    )
    point_collecte = models.CharField(max_length=200)
    point_livraison = models.CharField(max_length=200)
    type_livreur = models.CharField(max_length=50, blank=True)
    distance_km = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True)
    statut = models.CharField(max_length=20, choices=Statut.choices, default=Statut.CREE)
    livreur = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="missions",
        limit_choices_to={"role": "logistique"},
    )
    date_creation = models.DateTimeField(default=timezone.now)
    date_livraison = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-date_creation", "-pk"]

    def __str__(self):
        return f"Mission #{self.pk} — {self.don.titre}"


# ---------------------------------------------------------------------------
# Support : traçabilité, notifications, signalements
# ---------------------------------------------------------------------------

class HistoriqueStatut(models.Model):
    """Trace chaque changement de statut (BF11)."""

    class Objet(models.TextChoices):
        DON = "don", _("Don")
        DEMANDE = "demande", _("Demande d'aide")
        RESERVATION = "reservation", _("Réservation")
        MISSION = "mission", _("Mission")

    objet_type = models.CharField(max_length=20, choices=Objet.choices)
    objet_id = models.PositiveBigIntegerField()
    ancien_statut = models.CharField(max_length=20, blank=True)
    nouveau_statut = models.CharField(max_length=20)
    acteur = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    commentaire = models.CharField(max_length=200, blank=True)
    date = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["date", "pk"]
        indexes = [models.Index(fields=["objet_type", "objet_id"])]

    def __str__(self):
        return f"{self.objet_type} #{self.objet_id} : {self.ancien_statut or '∅'} → {self.nouveau_statut}"


class Notification(models.Model):
    destinataire = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications")
    titre = models.CharField(max_length=120)
    message = models.TextField(blank=True)
    lien = models.CharField(max_length=200, blank=True)
    lue = models.BooleanField(default=False)
    date = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-date", "-pk"]
        indexes = [models.Index(fields=["destinataire", "lue"])]

    def __str__(self):
        return f"{self.destinataire} — {self.titre}"


class Signalement(models.Model):
    class Statut(models.TextChoices):
        OUVERT = "OUVERT", _("Ouvert")
        EN_COURS = "EN_COURS", _("En cours de traitement")
        TRAITE = "TRAITE", _("Traité")

    auteur = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="signalements")
    don = models.ForeignKey(Don, on_delete=models.SET_NULL, null=True, blank=True, related_name="signalements")
    demande = models.ForeignKey(DemandeAide, on_delete=models.SET_NULL, null=True, blank=True, related_name="signalements")
    motif = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    statut = models.CharField(max_length=20, choices=Statut.choices, default=Statut.OUVERT)
    traite_par = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    date = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-date", "-pk"]

    def __str__(self):
        return f"Signalement #{self.pk} — {self.motif}"
