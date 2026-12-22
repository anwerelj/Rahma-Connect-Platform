"""
Remplit la base avec les données de départ.

    python manage.py seed                      # catégories uniquement
    python manage.py seed --admin-email a@b.tn # + compte administrateur (mot de passe demandé)
    python manage.py seed --demo               # + comptes et données de démonstration

La commande est idempotente : on peut la relancer sans créer de doublons.
Les comptes de démonstration utilisent tous le mot de passe DEMO_PASSWORD
ci-dessous — à n'utiliser qu'en développement local.
"""

import os
from datetime import timedelta
from getpass import getpass

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from core import services
from core.models import Besoin, Categorie, DemandeAide, Don, Stock, Utilisateur

# Mot de passe commun des comptes de démonstration (développement uniquement).
DEMO_PASSWORD = "RahmaDemo2026!"

CATEGORIES = [
    ("Alimentation", "Repas, produits alimentaires, produits emballés"),
    ("Vêtements", "Vêtements, chaussures, couvertures"),
    ("Éducation", "Livres, cahiers, stylos, sacs, fournitures"),
    ("Informatique", "Ordinateurs, écrans, claviers, imprimantes"),
    ("Maison", "Meubles, équipements, literie"),
]

# Comptes de démonstration : (email, nom, rôle, ville, latitude, longitude)
DEMO_USERS = [
    ("donateur@demo.tn", "Restaurant El Medina", "donateur", "Tunis", 36.7992, 10.1706),
    ("donateur2@demo.tn", "Sami Ben Ali", "donateur", "Ariana", 36.8665, 10.1647),
    ("association@demo.tn", "Association Rahma Tunis", "association", "Tunis", 36.8065, 10.1815),
    ("association2@demo.tn", "Croissant Solidaire Sfax", "association", "Sfax", 34.7406, 10.7603),
    ("beneficiaire@demo.tn", "Amel Trabelsi", "beneficiaire", "La Marsa", 36.8782, 10.3247),
    ("livreur@demo.tn", "Karim Transport", "logistique", "Ben Arous", 36.7531, 10.2189),
]

# Histoires complètes de démonstration (cf. Command._histoires_terminees).
HISTOIRE_DEMANDE = {
    "titre": "Colis alimentaire pour ma famille",
    "description": "Famille de quatre personnes, fin de mois difficile.",
    "motif": "Perte d'emploi",
    "don": "Colis alimentaire familial (démo livrée)",
}
HISTOIRE_DISTRIBUTION = "Couvertures en laine (démo distribuée)"


class Command(BaseCommand):
    help = "Crée les catégories, un administrateur et (optionnellement) des données de démonstration."

    def add_arguments(self, parser):
        parser.add_argument("--admin-email", help="Crée (ou met à jour) un compte administrateur avec cet e-mail.")
        parser.add_argument("--admin-nom", default="Administrateur")
        parser.add_argument("--demo", action="store_true", help="Ajoute des comptes et des données de démonstration.")

    @transaction.atomic
    def handle(self, *args, **opts):
        self._categories()
        if opts["admin_email"]:
            self._admin(opts["admin_email"], opts["admin_nom"])
        if opts["demo"]:
            self._demo()
        self.stdout.write(self.style.SUCCESS("Terminé."))

    # ------------------------------------------------------------------

    def _categories(self):
        for nom, description in CATEGORIES:
            _, created = Categorie.objects.get_or_create(nom=nom, defaults={"description": description})
            if created:
                self.stdout.write(f"  + catégorie {nom}")

    def _admin(self, email, nom):
        email = email.strip().lower()
        password = os.getenv("RAHMA_ADMIN_PASSWORD") or getpass(f"Mot de passe pour {email} : ")
        user = Utilisateur.objects.filter(email=email).first() or Utilisateur(email=email)
        try:
            validate_password(password, user)
        except ValidationError as e:
            raise CommandError(" ".join(e.messages))
        user.nom = user.nom or nom
        user.role = Utilisateur.Role.ADMIN
        user.is_staff = True
        user.is_superuser = True
        user.is_active = True
        user.set_password(password)
        user.save()
        self.stdout.write(f"  + administrateur {email}")

    def _demo(self):
        users = {}
        for email, nom, role, ville, lat, lon in DEMO_USERS:
            user = Utilisateur.objects.filter(email=email).first()
            if user is None:
                user = services.inscrire_utilisateur(
                    nom=nom, email=email, password=DEMO_PASSWORD, role=role, ville=ville,
                    latitude=lat, longitude=lon, telephone="+216 70 000 000",
                )
                self.stdout.write(f"  + compte démo {email} ({role})")
            users[email] = user

        asso = users["association@demo.tn"]
        profil = services.assurer_profil(asso)
        profil.statut_verification = "VERIFIEE"
        profil.save(update_fields=["statut_verification"])

        if Don.objects.exists():
            self.stdout.write("  (données de démo déjà présentes — dons/demandes non recréés)")
        else:
            self._donnees_demo(users, asso)
        self._histoires_terminees(users, asso)

    def _donnees_demo(self, users, asso):
        cat = {c.nom: c for c in Categorie.objects.all()}
        donateur, donateur2 = users["donateur@demo.tn"], users["donateur2@demo.tn"]
        today = timezone.localdate()

        dons = [
            (donateur, "Repas chauds (20 portions)", "Alimentation", "Couscous et légumes préparés ce midi.", 20, "Frais", "Tunis — Médina", today + timedelta(days=1)),
            (donateur, "Colis de produits secs", "Alimentation", "Pâtes, riz, conserves, huile.", 10, "Emballé", "Tunis — Médina", today + timedelta(days=60)),
            (donateur2, "Ordinateur portable Dell", "Informatique", "Core i5, 8 Go RAM, chargeur inclus.", 1, "Très bon", "Ariana", None),
            (donateur2, "Manteaux d'hiver enfants", "Vêtements", "Tailles 6-10 ans, propres.", 8, "Bon", "Ariana", None),
            (donateur2, "Fournitures scolaires", "Éducation", "Cahiers, stylos, trousses.", 30, "Neuf", "Ariana", None),
        ]
        for d, titre, c, desc, qte, etat, loc, limite in dons:
            services.publier_don(d, titre=titre, categorie=cat[c], description=desc, quantite=qte,
                                 etat=etat, localisation=loc, date_limite=limite)

        benef = users["beneficiaire@demo.tn"]
        demandes = [
            ("Ordinateur pour mes études", "Informatique", "Étudiante en 2e année, je n'ai pas d'ordinateur.", 1, "Études universitaires", "ELEVEE"),
            ("Vêtements chauds pour mes enfants", "Vêtements", "Deux enfants de 7 et 9 ans.", 2, "Hiver, revenus faibles", "URGENTE"),
        ]
        for titre, c, desc, qte, motif, prio in demandes:
            services.soumettre_demande(benef, titre=titre, categorie=cat[c], description=desc, quantite=qte,
                                       motif=motif, priorite=prio, localisation="La Marsa")

        Besoin.objects.create(association=asso, categorie=cat["Alimentation"], description="Colis alimentaires pour 15 familles",
                              quantite=15, priorite="ELEVEE", localisation="Tunis")
        Stock.objects.create(association=asso, nom="Colis alimentaires", categorie=cat["Alimentation"],
                             quantite_actuelle=4, stock_min=10, stock_max=50)
        Stock.objects.create(association=asso, nom="Couvertures", categorie=cat["Vêtements"],
                             quantite_actuelle=25, stock_min=10, stock_max=40)
        self.stdout.write("  + dons, demandes, besoin et stock de démonstration")

    def _histoires_terminees(self, users, asso):
        """
        Deux dons menés jusqu'au bout, pour que les tableaux de bord et la page Impact
        (BF10, BF13) affichent de vrais chiffres. Tout passe par les services, comme
        dans l'application : historique, notifications et stock sont donc réels.
        Créées une seule fois (repérées par leur titre).
        """
        if Don.objects.filter(titre=HISTOIRE_DEMANDE["don"]).exists():
            return
        cat = {c.nom: c for c in Categorie.objects.all()}
        donateur, donateur2 = users["donateur@demo.tn"], users["donateur2@demo.tn"]
        benef, livreur = users["beneficiaire@demo.tn"], users["livreur@demo.tn"]

        # 1) Une demande d'aide satisfaite de bout en bout, avec livraison.
        h = HISTOIRE_DEMANDE
        demande = services.soumettre_demande(
            benef, titre=h["titre"], categorie=cat["Alimentation"], description=h["description"],
            quantite=1, motif=h["motif"], priorite="ELEVEE", localisation="La Marsa",
        )
        services.traiter_demande(demande.pk, "VALIDE", asso)
        don = services.publier_don(
            donateur, titre=h["don"], categorie=cat["Alimentation"],
            description="Riz, pâtes, huile, conserves et lait pour une semaine.",
            quantite=12, etat="Emballé", localisation="Tunis — Médina",
        )
        reservation = services.reserver_don(don.pk, asso, demande=demande)
        services.repondre_reservation(reservation.pk, "CONFIRMEE", donateur)
        mission = services.creer_mission(don.pk, asso)
        for etape in ("ACCEPTE", "EN_ROUTE", "RECUPERE", "EN_LIVRAISON", "LIVRE"):
            services.avancer_mission(mission.pk, etape, livreur)
        services.confirmer_reception_demande(demande.pk, benef)

        # 2) Un don reçu par l'association puis distribué (il passe par son stock).
        don = services.publier_don(
            donateur2, titre=HISTOIRE_DISTRIBUTION, categorie=cat["Vêtements"],
            description="Couvertures en laine, lavées.", quantite=6, etat="Bon", localisation="Ariana",
        )
        services.reserver_don(don.pk, asso)
        reservation = don.reservations.get()
        services.repondre_reservation(reservation.pk, "CONFIRMEE", donateur2)
        services.changer_statut_don(don.pk, "COLLECTE", donateur2)
        services.changer_statut_don(don.pk, "RECU", asso)
        services.changer_statut_don(don.pk, "DISTRIBUE", asso)
        self.stdout.write("  + 2 dons menés jusqu'au bout (livraison et distribution)")
