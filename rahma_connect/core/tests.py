from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.core import mail
from django.core.cache import cache
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import activate, gettext, override
from rest_framework.test import APIClient

from . import services
from .models import (
    Besoin, Categorie, DemandeAide, Don, HistoriqueStatut, Mission, MouvementStock,
    Notification, ProfilAssociation, ProfilBeneficiaire, Reservation, Signalement,
    Stock, Utilisateur,
)

PASSWORD = "Test-Pass-2026"


def reset_link_args(user):
    """uid + jeton tels qu'envoyés dans l'e-mail de réinitialisation."""
    from django.contrib.auth.tokens import default_token_generator
    from django.utils.encoding import force_bytes
    from django.utils.http import urlsafe_base64_encode
    return [urlsafe_base64_encode(force_bytes(user.pk)), default_token_generator.make_token(user)]


class BaseTestCase(TestCase):
    def setUp(self):
        cache.clear()  # compteurs de limitation (rate limit) remis à zéro
        self.category = Categorie.objects.create(nom="Alimentation")
        self.donor = self.create_user("donateur", "donor@example.com")
        self.association = self.create_user("association", "association@example.com", ville="Tunis")
        # Seule une association vérifiée peut réserver des dons (BF2).
        ProfilAssociation.objects.filter(utilisateur=self.association).update(statut_verification="VERIFIEE")
        self.beneficiary = self.create_user("beneficiaire", "beneficiary@example.com")
        self.logistician = self.create_user("logistique", "logistician@example.com")

    def create_user(self, role, email, **extra):
        return services.inscrire_utilisateur(
            nom=email.split("@")[0], email=email, password=PASSWORD, role=role, **extra,
        )

    def set_pending(self, association):
        ProfilAssociation.objects.filter(utilisateur=association).update(statut_verification="EN_ATTENTE")

    def post_action(self, user, kind, pk, code, next_url="/", **extra):
        self.client.force_login(user)
        return self.client.post(
            reverse("change_status"),
            {"kind": kind, "pk": pk, "code": code, "next": next_url, **extra},
        )

    def create_donation(self, status="DISPONIBLE", donor=None):
        return Don.objects.create(
            titre="Colis alimentaire",
            categorie=self.category,
            description="Produits alimentaires",
            quantite=3,
            etat="Emballé",
            localisation="Tunis",
            statut=status,
            donateur=donor or self.donor,
        )

    def create_request(self, status):
        return DemandeAide.objects.create(
            beneficiaire=self.beneficiary,
            categorie=self.category,
            titre="Besoin alimentaire",
            description="Demande de produits alimentaires",
            quantite=2,
            motif="Besoin urgent",
            priorite="MOYENNE",
            localisation="Tunis",
            statut=status,
        )


class HomePageTests(TestCase):
    def test_homepage_is_public_and_has_about_and_contact_sections(self):
        response = self.client.get(reverse("home"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "core/common/home.html")
        self.assertContains(response, 'href="/#about">À propos</a>')
        self.assertContains(response, 'href="/#contact">Contact</a>')
        self.assertContains(response, 'id="about"')
        self.assertContains(response, 'id="contact"')


class AccountTests(BaseTestCase):
    def test_registration_creates_account_profile_and_logs_in(self):
        response = self.client.post(reverse("register"), {
            "nom": "Nouvelle personne",
            "email": "New@Example.com",
            "telephone": "12345678", "ville": "Tunis",
            "role": "beneficiaire",
            "mot_de_passe": PASSWORD,
            "confirmation": PASSWORD,
        })

        self.assertRedirects(response, reverse("dashboard"))
        user = Utilisateur.objects.get(email="new@example.com")
        self.assertTrue(ProfilBeneficiaire.objects.filter(utilisateur=user).exists())
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.pk)

    def test_registration_cannot_create_admin(self):
        response = self.client.post(reverse("register"), {
            "nom": "Pirate", "email": "x@example.com", "telephone": "1",
            "role": "admin", "mot_de_passe": PASSWORD, "confirmation": PASSWORD,
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Utilisateur.objects.filter(email="x@example.com").exists())

    def test_association_profile_starts_unverified(self):
        self.assertEqual(self.association.profil_association.statut_verification, "EN_ATTENTE")

    def test_login_and_logout(self):
        response = self.client.post(reverse("login"), {"email": self.donor.email, "mot_de_passe": PASSWORD})
        self.assertRedirects(response, reverse("dashboard"))
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.donor.pk)

        response = self.client.get(reverse("logout"))
        self.assertRedirects(response, reverse("home"))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_blocked_user_cannot_login(self):
        self.donor.is_active = False
        self.donor.save()
        response = self.client.post(reverse("login"), {"email": self.donor.email, "mot_de_passe": PASSWORD})
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_anonymous_is_redirected_to_login_with_next(self):
        response = self.client.get(reverse("mes_dons"))
        self.assertRedirects(response, f"{reverse('login')}?next={reverse('mes_dons')}")

    def test_wrong_role_is_redirected(self):
        self.client.force_login(self.beneficiary)
        response = self.client.get(reverse("mes_dons"))
        self.assertRedirects(response, reverse("dashboard"))

    def test_password_change_keeps_user_logged_in(self):
        self.client.force_login(self.donor)
        response = self.client.post(reverse("profil"), {
            "nom": "donor", "email": self.donor.email, "telephone": "", "ville": "",
            "mot_de_passe_actuel": PASSWORD,
            "nouveau_mot_de_passe": "Another-Pass-2026",
            "confirmation_mot_de_passe": "Another-Pass-2026",
        })
        self.assertRedirects(response, reverse("profil"))
        self.donor.refresh_from_db()
        self.assertTrue(self.donor.check_password("Another-Pass-2026"))
        self.assertEqual(self.client.get(reverse("profil")).status_code, 200)

    def test_password_reset_flow(self):
        response = self.client.post(reverse("mot_de_passe_oublie"), {"email": self.donor.email})
        self.assertRedirects(response, reverse("login"))
        self.assertEqual(len(mail.outbox), 1)

        # Utilise le lien réellement envoyé (le jeton contient un horodatage).
        import re
        url = re.search(r"https?://testserver(/reinitialisation-mot-de-passe/\S+/)", mail.outbox[0].body).group(1)
        response = self.client.post(url, {
            "nouveau_mot_de_passe": "nouveauPass123",
            "confirmation": "nouveauPass123",
        })
        self.assertRedirects(response, reverse("login"))

        response = self.client.post(reverse("login"), {"email": self.donor.email, "mot_de_passe": "nouveauPass123"})
        self.assertRedirects(response, reverse("dashboard"))

    def test_password_reset_link_printed_in_console_works(self):
        """Le lien affiché dans la console doit rester entier (une seule ligne)."""
        import io
        import re
        for langue, encodage in (("fr", "utf-8"), ("ar", "utf-8"), ("ar", "cp1252")):
            with self.subTest(langue=langue, encodage=encodage):
                self.donor.langue = langue
                self.donor.save()
                console = io.TextIOWrapper(io.BytesIO(), encoding=encodage)
                with override_settings(EMAIL_BACKEND="core.console_email.EmailBackend"), \
                        patch("sys.stdout", console):
                    self.client.post(reverse("mot_de_passe_oublie"), {"email": self.donor.email})
                console.seek(0)
                lien = re.search(r"http://testserver(\S+)", console.read()).group(1)
                response = self.client.get(lien)
                self.assertEqual(response.status_code, 200)
                self.assertTemplateUsed(response, "core/common/mot_de_passe_reinit.html")

    def test_password_reset_link_is_single_use(self):
        url = reverse("reinitialiser_mot_de_passe", args=reset_link_args(self.donor))
        self.client.post(url, {"nouveau_mot_de_passe": "nouveauPass123", "confirmation": "nouveauPass123"})
        response = self.client.post(url, {"nouveau_mot_de_passe": "autrePass456", "confirmation": "autrePass456"})
        self.assertRedirects(response, reverse("mot_de_passe_oublie"))
        self.donor.refresh_from_db()
        self.assertTrue(self.donor.check_password("nouveauPass123"))

    def test_password_reset_does_not_reveal_unknown_email(self):
        response = self.client.post(reverse("mot_de_passe_oublie"), {"email": "nobody@example.com"})
        self.assertRedirects(response, reverse("login"))
        self.assertEqual(len(mail.outbox), 0)

    def test_registration_rejects_weak_password(self):
        response = self.client.post(reverse("register"), {
            "nom": "Weak", "email": "weak@example.com", "telephone": "123", "role": "donateur",
            "mot_de_passe": "12345678", "confirmation": "12345678",
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Utilisateur.objects.filter(email="weak@example.com").exists())

    def test_my_donations_use_user_id_not_name(self):
        homonyme = self.create_user("donateur", "other@example.com")
        homonyme.nom = self.donor.nom
        homonyme.save()
        self.create_donation(donor=homonyme)

        self.client.force_login(self.donor)
        response = self.client.get(reverse("mes_dons"))
        self.assertEqual(list(response.context["donations"]), [])


class FormTests(BaseTestCase):
    def test_donation_form_creates_donation_with_ref_and_history(self):
        self.client.force_login(self.donor)
        response = self.client.post(reverse("don_nouveau"), {
            "categorie": self.category.pk,
            "titre": "Vêtements chauds",
            "description": "Manteaux en bon état",
            "quantite": 4,
            "etat": "Bon",
            "localisation": "Tunis",
            "date_limite": "",
        })

        self.assertRedirects(response, reverse("mes_dons"))
        donation = Don.objects.get(titre="Vêtements chauds")
        self.assertEqual(donation.donateur, self.donor)
        self.assertEqual(donation.statut, "DISPONIBLE")
        self.assertRegex(donation.ref, r"^RAHMA-DON-\d{4}-\d{4,}$")
        self.assertEqual(services.historique(donation).count(), 1)

    def test_help_request_form_creates_pending_request(self):
        self.client.force_login(self.beneficiary)
        response = self.client.post(reverse("demande_nouvelle"), {
            "categorie": self.category.pk,
            "titre": "Aide alimentaire",
            "description": "Produits alimentaires de base",
            "quantite": 2,
            "motif": "Besoin familial",
            "priorite": "URGENTE",
            "localisation": "Tunis",
        })

        self.assertRedirects(response, reverse("mes_demandes"))
        help_request = DemandeAide.objects.get(titre="Aide alimentaire")
        self.assertEqual(help_request.beneficiaire, self.beneficiary)
        self.assertEqual(help_request.statut, "EN_ATTENTE")

    def test_need_form_creates_need_owned_by_association(self):
        self.client.force_login(self.association)
        response = self.client.post(reverse("asso_besoin_nouveau"), {
            "categorie": self.category.pk,
            "description": "Couvertures",
            "quantite": 12,
            "priorite": "ELEVEE",
            "localisation": "Tunis",
        })

        self.assertRedirects(response, reverse("asso_besoins"))
        need = Besoin.objects.get(description="Couvertures")
        self.assertEqual(need.association, self.association)

    def test_donation_filter_returns_matching_results(self):
        self.create_donation()
        other = self.create_donation()
        other.titre = "Livres scolaires"
        other.save(update_fields=["titre"])
        self.client.force_login(self.association)

        response = self.client.get(reverse("dons_liste"), {"q": "Colis"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual([d.titre for d in response.context["donations"]], ["Colis alimentaire"])


# BF9 — position sur les formulaires web (GPS ou nom de ville)

class GeolocationFormTests(BaseTestCase):
    SFAX = (Decimal("34.7406"), Decimal("10.7603"))

    def coords(self, obj):
        obj.refresh_from_db()
        return obj.latitude, obj.longitude

    def donation_data(self, **extra):
        data = {"categorie": self.category.pk, "titre": "Couvertures", "description": "Lot",
                "quantite": 2, "etat": "Bon", "localisation": "Tunis"}
        data.update(extra)
        return data

    def test_city_lookup(self):
        from .services.geo import coordonnees_ville
        self.assertEqual(coordonnees_ville("sfax"), self.SFAX)
        self.assertEqual(coordonnees_ville("La Marsa, Tunis"), (Decimal("36.8782"), Decimal("10.3247")))
        self.assertEqual(coordonnees_ville("GABES centre"), coordonnees_ville("Gabès"))
        self.assertEqual(coordonnees_ville("El Kef"), coordonnees_ville("Le Kef"))
        self.assertIsNone(coordonnees_ville("Tunisie"))  # mot entier seulement
        self.assertIsNone(coordonnees_ville("Quelque part"))
        self.assertIsNone(coordonnees_ville(""))
        self.assertIsNone(coordonnees_ville(None))

    def test_registration_uses_city_or_gps(self):
        base = {"telephone": "1", "role": "donateur", "mot_de_passe": PASSWORD, "confirmation": PASSWORD}
        self.client.post(reverse("register"), {**base, "nom": "A", "email": "a@example.com", "ville": "Sfax"})
        user = Utilisateur.objects.get(email="a@example.com")
        self.assertEqual((user.ville, user.latitude, user.longitude), ("Sfax",) + self.SFAX)

        self.client.logout()
        self.client.post(reverse("register"), {**base, "nom": "B", "email": "b@example.com", "ville": "Sfax",
                                               "latitude": "36.5", "longitude": "10.25"})
        user = Utilisateur.objects.get(email="b@example.com")
        self.assertEqual((user.latitude, user.longitude), (Decimal("36.5"), Decimal("10.25")))

    def test_registration_requires_city_and_rejects_bad_coordinates(self):
        base = {"nom": "C", "email": "c@example.com", "telephone": "1", "role": "donateur",
                "mot_de_passe": PASSWORD, "confirmation": PASSWORD}
        self.assertEqual(self.client.post(reverse("register"), base).status_code, 200)
        r = self.client.post(reverse("register"), {**base, "ville": "Sfax", "latitude": "999", "longitude": "10"})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Utilisateur.objects.filter(email="c@example.com").exists())

    def test_donation_coordinates_gps_then_city_then_donor(self):
        Utilisateur.objects.filter(pk=self.donor.pk).update(latitude=36.8, longitude=10.17)
        self.client.force_login(self.donor)
        self.client.post(reverse("don_nouveau"), self.donation_data(latitude="35.1", longitude="9.5"))
        self.client.post(reverse("don_nouveau"), self.donation_data(localisation="Sfax"))
        self.client.post(reverse("don_nouveau"), self.donation_data(localisation="Mon quartier"))
        gps, ville, repli = Don.objects.order_by("pk")
        self.assertEqual(self.coords(gps), (Decimal("35.1"), Decimal("9.5")))
        self.assertEqual(self.coords(ville), self.SFAX)
        self.assertEqual(self.coords(repli), (Decimal("36.8"), Decimal("10.17")))

    def test_editing_without_position_keeps_existing_coordinates(self):
        don = self.create_donation()
        Don.objects.filter(pk=don.pk).update(latitude=35.5, longitude=11.0)
        self.client.force_login(self.donor)
        self.client.post(reverse("don_modifier", args=[don.pk]), self.donation_data(localisation="Chez moi"))
        self.assertEqual(self.coords(don), (Decimal("35.5"), Decimal("11.0")))
        self.client.post(reverse("don_modifier", args=[don.pk]), self.donation_data(localisation="Sfax"))
        self.assertEqual(self.coords(don), self.SFAX)

    def test_resaving_without_changes_keeps_precise_gps_position(self):
        # Les formulaires d'édition renvoient la position enregistrée : elle ne doit pas
        # être remplacée par le centre-ville correspondant au texte.
        Utilisateur.objects.filter(pk=self.donor.pk).update(ville="Tunis", latitude=36.8123, longitude=10.1987)
        self.client.force_login(self.donor)
        html = self.client.get(reverse("profil")).content.decode()
        self.assertIn('value="36.812300"', html)
        self.client.post(reverse("profil"), {
            "nom": "Donor", "email": self.donor.email, "telephone": "", "ville": "Tunis",
            "latitude": "36.812300", "longitude": "10.198700",
        })
        self.assertEqual(self.coords(self.donor), (Decimal("36.8123"), Decimal("10.1987")))

        don = self.create_donation()
        Don.objects.filter(pk=don.pk).update(latitude=36.8123, longitude=10.1987)
        html = self.client.get(reverse("don_modifier", args=[don.pk])).content.decode()
        self.assertIn('value="10.198700"', html)
        self.client.post(reverse("don_modifier", args=[don.pk]),
                         self.donation_data(latitude="36.812300", longitude="10.198700"))
        self.assertEqual(self.coords(don), (Decimal("36.8123"), Decimal("10.1987")))

    def test_help_request_and_profile_get_coordinates(self):
        self.client.force_login(self.beneficiary)
        self.client.post(reverse("demande_nouvelle"), {
            "categorie": self.category.pk, "titre": "Couches", "description": "Bébé", "quantite": 1,
            "motif": "Naissance", "priorite": "MOYENNE", "localisation": "Sfax",
        })
        self.assertEqual(self.coords(DemandeAide.objects.get()), self.SFAX)

        self.client.force_login(self.association)
        self.client.post(reverse("profil"), {
            "nom": "Asso", "email": self.association.email, "telephone": "", "ville": "Sfax",
            "numero_enregistrement": "RNE-1", "description": "",
        })
        self.assertEqual(self.coords(self.association), self.SFAX)

    def test_api_sign_up_and_profile_position(self):
        api = APIClient()
        base = {"nom": "M", "password": PASSWORD, "role": "donateur"}

        def inscrire(email, **extra):
            r = api.post(reverse("api:register"), {**base, "email": email, **extra}, format="json")
            self.assertEqual(r.status_code, 201, r.data)
            return Utilisateur.objects.get(email=email)

        user = inscrire("ville@example.com", ville="Sfax")
        self.assertEqual(self.coords(user), self.SFAX)
        gps = inscrire("gps@example.com", ville="Sfax", latitude="36.5", longitude="10.25")
        self.assertEqual(self.coords(gps), (Decimal("36.5"), Decimal("10.25")))
        self.assertEqual(self.coords(inscrire("rien@example.com")), (None, None))
        r = api.post(reverse("api:register"), {**base, "email": "x@example.com", "latitude": "999"}, format="json")
        self.assertEqual(r.status_code, 400)

        def modifier(**champs):
            self.assertEqual(api.patch(reverse("api:me"), champs, format="json").status_code, 200)
            return self.coords(gps)

        api.force_authenticate(gps)
        precis = (Decimal("36.5"), Decimal("10.25"))
        self.assertEqual(modifier(telephone="1"), precis)
        self.assertEqual(modifier(ville="sfax", latitude=None, longitude=None), precis)  # même ville : GPS gardé
        self.assertEqual(modifier(ville="Quelque part"), precis)  # lieu inconnu, comme sur le web
        self.assertEqual(modifier(ville="Sfax"), self.SFAX)
        self.assertEqual(modifier(ville="Tunis", latitude="36.5", longitude="10.25"), precis)
        # Compte créé avant cette règle : une ville mais pas de position.
        Utilisateur.objects.filter(pk=gps.pk).update(ville="Sfax", latitude=None, longitude=None)
        gps.refresh_from_db()
        self.assertEqual(modifier(ville="Sfax"), self.SFAX)

    def test_api_donation_and_request_position(self):
        api = APIClient()
        for user, url, detail, extra in (
            (self.donor, "api:dons", "api:don_detail", {"etat": "Bon"}),
            (self.beneficiary, "api:demandes", "api:demande_detail", {"motif": "Hiver"}),
        ):
            with self.subTest(url=url):
                Utilisateur.objects.filter(pk=user.pk).update(latitude=36.8, longitude=10.17)
                user.refresh_from_db()
                api.force_authenticate(user)
                data = {"titre": "T", "categorie": self.category.pk, "description": "D", "quantite": 1, **extra}

                def position(r):
                    self.assertIn(r.status_code, (200, 201), r.data)
                    return Decimal(r.data["latitude"]), Decimal(r.data["longitude"])

                cree = api.post(reverse(url), {**data, "localisation": "Sfax"}, format="json")
                self.assertEqual(position(cree), self.SFAX)
                inconnu = api.post(reverse(url), {**data, "localisation": "Mon quartier"}, format="json")
                self.assertEqual(position(inconnu), (Decimal("36.8"), Decimal("10.17")))
                lien = reverse(detail, args=[cree.data["id"]])
                gps = {"latitude": "35.1", "longitude": "9.5"}
                self.assertEqual(position(api.patch(lien, gps, format="json")), (Decimal("35.1"), Decimal("9.5")))
                self.assertEqual(position(api.patch(lien, {"localisation": "Sfax", "titre": "U"}, format="json")),
                                 (Decimal("35.1"), Decimal("9.5")))
                self.assertEqual(position(api.patch(lien, {"localisation": "Tunis"}, format="json")),
                                 (Decimal("36.8065"), Decimal("10.1815")))

    def test_forms_show_position_button_hooks(self):
        self.client.force_login(self.donor)
        html = self.client.get(reverse("don_nouveau")).content.decode()
        self.assertIn('data-geo="1"', html)
        self.assertIn('id="villes-tn"', html)
        self.assertIn('type="hidden" name="latitude"', html)
        html = self.client.get(reverse("profil")).content.decode()
        self.assertIn('type="hidden" name="longitude"', html)


class DatabaseMessageTests(SimpleTestCase):
    """Message affiché au démarrage du serveur : la base active, jamais le mot de passe."""

    def test_message(self):
        from .apps import description_base

        pg = description_base({
            "ENGINE": "django.db.backends.postgresql", "NAME": "rahma_connect", "USER": "u",
            "PASSWORD": "motdepasse-secret", "HOST": "localhost", "PORT": "5432",
        })
        self.assertIn("PostgreSQL (rahma_connect sur localhost:5432)", pg)
        self.assertNotIn("motdepasse-secret", pg)
        self.assertIn("SQLite (db.sqlite3)", description_base({
            "ENGINE": "django.db.backends.sqlite3", "NAME": "C:/projet/db.sqlite3"}))


# IA — matching par score (§8.2)

class MatchingScoreTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.informatique = Categorie.objects.create(nom="Informatique")
        self.place(self.association, "36.8065", "10.1815")  # Tunis
        self.demande = DemandeAide.objects.create(
            beneficiaire=self.beneficiary, association=self.association, categorie=self.informatique,
            titre="Ordinateur pour mes études", description="Études", quantite=1, motif="Études",
            priorite="ELEVEE", localisation="Sfax", latitude=Decimal("34.7406"), longitude=Decimal("10.7603"),
            statut="VALIDE",
        )

    def place(self, obj, lat, lon):
        obj.latitude, obj.longitude = Decimal(lat), Decimal(lon)
        obj.save(update_fields=["latitude", "longitude"])

    def don(self, titre, lat="36.8065", lon="10.1815", **extra):
        champs = {"description": "Bon matériel", "quantite": 1, "etat": "Bon", "localisation": "Tunis",
                  "categorie": self.informatique, "donateur": self.donor, **extra}
        return Don.objects.create(
            titre=titre, latitude=lat and Decimal(lat), longitude=lon and Decimal(lon), **champs)

    def evaluer(self, don):
        trouve = next(d for d in services.dons_compatibles(self.demande) if d.pk == don.pk)
        return trouve, {c["cle"]: c for c in trouve.criteres}

    def test_weights_match_the_spec(self):
        from .services.parametres import poids_du_score
        self.assertEqual(poids_du_score(), {"compatibilite": 35, "urgence": 25, "distance": 20, "quantite": 10, "historique": 10})

    def test_exact_score_is_the_sum_of_its_criteria(self):
        don, c = self.evaluer(self.don("Ordinateurs portables Dell"))
        points = {cle: critere["points"] for cle, critere in c.items()}
        self.assertEqual(points, {"compatibilite": 35, "urgence": 19, "distance": 20, "quantite": 10, "historique": 0})
        self.assertEqual(don.score, 84)

    def test_perfect_match_scores_100(self):
        DemandeAide.objects.filter(pk=self.demande.pk).update(
            priorite="URGENTE", date_creation=timezone.now() - timedelta(days=45))
        self.demande.refresh_from_db()
        self.assertEqual(self.evaluer(self.don("Ordinateur"))[0].score, 100)

    def test_ranking_best_first(self):
        tablette = self.don("Tablette")
        loin = self.don("Ordinateur fixe", "36.4561", "10.7376")  # Nabeul
        proche = self.don("Ordinateur portable")
        autre = self.create_donation()  # autre catégorie : jamais proposée
        ids = [d.pk for d in services.dons_compatibles(self.demande)]
        self.assertEqual(ids, [proche.pk, loin.pk, tablette.pk])
        self.assertNotIn(autre.pk, ids)

    def test_distance_is_measured_from_the_association(self):
        don, c = self.evaluer(self.don("Ordinateur"))
        self.assertEqual(don.distance_km, 0)  # l'association est à Tunis, la demande à Sfax
        self.assertIn("l'association", c["distance"]["explication"])

    def test_distance_falls_back_to_the_request(self):
        Utilisateur.objects.filter(pk=self.association.pk).update(latitude=None, longitude=None)
        self.demande = DemandeAide.objects.get(pk=self.demande.pk)
        don, c = self.evaluer(self.don("Ordinateur", "34.7406", "10.7603"))
        self.assertEqual((don.distance_km, c["distance"]["points"]), (0, 20))
        self.assertIn("la demande", c["distance"]["explication"])

    def test_far_or_unknown_distance_gives_no_points(self):
        _, loin = self.evaluer(self.don("Ordinateur", "33.8815", "10.0982"))  # Gabès
        _, inconnue = self.evaluer(self.don("Ordinateur", None, None))
        self.assertEqual(loin["distance"]["points"], 0)
        self.assertEqual(inconnue["distance"]["points"], 0)
        self.assertEqual(inconnue["distance"]["explication"], "Distance inconnue")

    def test_partial_quantity(self):
        self.demande.quantite = 4
        _, c = self.evaluer(self.don("Ordinateur", quantite=2))
        self.assertEqual(c["quantite"]["points"], 5)

    def test_close_expiry_date_raises_the_score(self):
        self.don("Ordinateur A", date_limite=timezone.localdate() + timedelta(days=90))
        bientot = self.don("Ordinateur B", date_limite=timezone.localdate() + timedelta(days=3))
        self.assertEqual(services.dons_compatibles(self.demande)[0].pk, bientot.pk)
        self.assertIn("gaspillage", self.evaluer(bientot)[1]["historique"]["explication"])

    def test_category_name_and_common_words_do_not_count_as_similar(self):
        self.demande.titre = "Besoin de matériel informatique pour ma famille"
        _, c = self.evaluer(self.don("Lot informatique pour famille", description="Divers"))
        self.assertEqual(c["compatibilite"]["points"], 21)
        self.demande.titre = "Aides urgentes pour familles"  # au pluriel aussi
        _, c = self.evaluer(self.don("Sacs pour familles", description="Divers"))
        self.assertEqual(c["compatibilite"]["points"], 21)

    def test_web_page_shows_score_and_reasons(self):
        self.don("Ordinateur portable")
        self.don("Tablette")
        self.client.force_login(self.association)
        page = self.client.get(reverse("asso_demande_dons", args=[self.demande.pk]))
        self.assertContains(page, "<strong>84</strong> / 100", html=False)
        self.assertContains(page, "Pourquoi ce score ?", count=2)
        self.assertContains(page, "Meilleur score", count=1)
        # La liste générale des dons n'a pas de demande de référence : pas de score.
        self.assertNotContains(self.client.get(reverse("dons_liste")), "Pourquoi ce score ?")

    def test_api_returns_score_and_criteria(self):
        don = self.don("Ordinateur portable")
        api = APIClient()
        api.force_authenticate(self.association)
        r = api.get(reverse("api:demande_dons_compatibles", args=[self.demande.pk]))
        self.assertEqual((r.data[0]["id"], r.data[0]["score"]), (don.pk, 84))
        self.assertEqual(sum(c["points"] for c in r.data[0]["criteres"]), 84)


class SettingsTests(MatchingScoreTests):
    """Paramètres de l'administrateur (BF8). Hérite des tests du score : enregistrer les défauts ne change rien."""

    def setUp(self):
        super().setUp()
        self.admin = Utilisateur.objects.create_superuser("admin@example.com", PASSWORD, nom="Admin")
        services.reinitialiser_parametres(self.admin)
        self.url = reverse("admin_parametres")

    def valeurs(self, **changements):
        return {**services.VALEURS_PAR_DEFAUT, **changements}

    def test_weights_change_the_ranking_and_reset_restores_it(self):
        semblable_loin = self.don("Ordinateur", "33.8815", "10.0982")  # Gabès
        different_proche = self.don("Tablette")
        ordre = lambda: [d.pk for d in services.dons_compatibles(self.demande)]
        self.client.force_login(self.admin)
        self.assertRedirects(self.client.post(self.url, self.valeurs(poids_compatibilite=55, poids_distance=0)), self.url)
        self.assertEqual(ordre(), [semblable_loin.pk, different_proche.pk])
        _, criteres = self.evaluer(different_proche)
        self.assertEqual((criteres["distance"]["points"], criteres["distance"]["pct"]), (0, 0))
        self.client.force_login(self.association)
        page = self.client.get(reverse("asso_demande_dons", args=[self.demande.pk]))
        self.assertNotContains(page, "0 / 0")
        self.client.force_login(self.admin)
        self.client.post(reverse("admin_parametres_defaut"))
        self.assertEqual(ordre(), [different_proche.pk, semblable_loin.pk])

    def test_invalid_values_are_refused(self):
        self.client.force_login(self.admin)
        page = self.client.post(self.url, self.valeurs(poids_urgence=30))
        self.assertContains(page, "doit faire 100 (actuellement 105)")
        for mauvais in ({"poids_urgence": -5, "poids_distance": 50}, {"delai_relance_heures": 0},
                        {"delai_relance_heures": 721}, {"poids_urgence": ""}):
            self.assertEqual(self.client.post(self.url, self.valeurs(**mauvais)).status_code, 200)
        with self.assertRaises(services.ActionRefusee):
            services.modifier_parametres(self.admin, **self.valeurs(poids_urgence=-5, poids_distance=50))
        parametres = services.lire_parametres()
        self.assertEqual({c: getattr(parametres, c) for c in services.CHAMPS_PARAMETRES}, services.VALEURS_PAR_DEFAUT)

    def test_database_refuses_weights_that_do_not_add_up(self):
        from django.db import IntegrityError, transaction
        from .models import Parametres
        with self.assertRaises(IntegrityError), transaction.atomic():
            Parametres.objects.update(poids_urgence=90)

    def test_follow_up_delay(self):
        don = self.create_donation()
        Mission.objects.create(don=don, association=self.association, point_collecte="A", point_livraison="B",
                               date_creation=timezone.now() - timedelta(hours=30))
        self.assertFalse(services.livraisons_supervisees(self.admin).get().a_relancer)
        services.modifier_parametres(self.admin, **self.valeurs(delai_relance_heures=24))
        self.assertTrue(services.livraisons_supervisees(self.admin).get().a_relancer)
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse("admin_livraisons")), "depuis 24 h.")

    def test_only_admin_has_access(self):
        for user in (self.donor, self.association):
            self.client.force_login(user)
            self.assertNotEqual(self.client.get(self.url).status_code, 200)
            self.client.post(self.url, self.valeurs(delai_relance_heures=5))
            with self.assertRaises(services.PermissionRefusee):
                services.modifier_parametres(user, **self.valeurs())
        self.assertEqual(services.lire_parametres().delai_relance_heures, 48)


# IA — prévision des besoins (§8.3)

@override_settings(PREVISIONS_DEMO=False)
class ForecastTests(BaseTestCase):
    def demandes(self, il_y_a, nombre, categorie=None, quantite=2, statut="EN_ATTENTE"):
        """`nombre` demandes datées du 15 du mois, `il_y_a` mois avant le mois en cours."""
        jour = timezone.localtime()
        total = jour.year * 12 + jour.month - 1 - il_y_a
        date = jour.replace(year=total // 12, month=total % 12 + 1, day=15, hour=12)
        for _ in range(nombre):
            demande = self.create_request(statut)
            DemandeAide.objects.filter(pk=demande.pk).update(
                date_creation=date, quantite=quantite, categorie=categorie or self.category)

    def historique(self, valeurs, **extra):
        """Une demande il y a 8 mois (début de la plateforme), puis `valeurs` jusqu'au mois dernier."""
        self.demandes(8, 1)
        for i, n in enumerate(valeurs):
            self.demandes(len(valeurs) - i, n, **extra)

    def test_follows_a_straight_trend(self):
        self.historique([2, 3, 4, 5, 6, 7])
        p = services.prevoir_besoins()
        self.assertTrue(p["disponible"])
        self.assertFalse(p["demo"])
        alimentation, = p["categories"]
        # Dernier mois complet : 7 ; mois en cours : 8 ; mois prochain : 9.
        self.assertEqual((alimentation["prevu"], alimentation["unites_prevues"]), (9, 18))
        self.assertEqual(alimentation["tendance"], "hausse")
        self.assertEqual(p["erreur_moyenne"], 0)

    def test_current_month_is_shown_but_not_used(self):
        self.historique([4, 4, 4, 4, 4, 4])
        self.demandes(0, 1)
        p = services.prevoir_besoins()
        self.assertEqual((p["categories"][0]["prevu"], p["categories"][0]["tendance"]), (4, "stable"))
        self.assertEqual([i["value"] for i in p["graphique"]["items"]], [4, 4, 4, 4, 4, 4, 1, 4])
        self.assertEqual([bool(i.get("prevision")) for i in p["graphique"]["items"]], [False] * 7 + [True])

    def test_never_negative(self):
        self.historique([6, 5, 4, 3, 1, 0])
        c = services.prevoir_besoins()["categories"][0]
        self.assertEqual((c["prevu"], c["unites_prevues"], c["tendance"]), (0, 0, "baisse"))

    def test_error_compares_with_real_months(self):
        # [1,2,3] annonce 5 (réel : 9) ; [1,2,3,4] annonce 6 (réel : 6) : écart moyen 2.
        self.historique([1, 2, 3, 4, 9, 6])
        self.assertEqual(services.prevoir_besoins()["erreur_moyenne"], 2)

    def test_categories_are_separate_and_cancelled_requests_ignored(self):
        autre = Categorie.objects.create(nom="Vêtements")
        self.historique([3, 3, 3])
        self.demandes(1, 5, statut="ANNULEE")
        for i in (1, 2, 3):
            self.demandes(i, 1, categorie=autre)
        prevu = {c["nom"]: c["prevu"] for c in services.prevoir_besoins()["categories"]}
        self.assertEqual(prevu["Vêtements"], 2)  # 0,0,0,1,1,1 : la tendance monte
        self.assertEqual(list(prevu), ["Alimentation", "Vêtements"])

    def test_first_partial_month_is_ignored(self):
        for i, n in ((4, 1), (3, 5), (2, 5), (1, 5)):
            self.demandes(i, n)
        p = services.prevoir_besoins()
        self.assertEqual((p["nb_mois"], p["categories"][0]["prevu"]), (3, 5))

    def test_not_enough_history(self):
        self.assertFalse(services.prevoir_besoins()["disponible"])
        for i in (3, 2, 1):  # le premier mois ne compte pas : 2 mois complets seulement
            self.demandes(i, 2)
        self.assertFalse(services.prevoir_besoins()["disponible"])
        self.client.force_login(self.association)
        self.assertContains(self.client.get(reverse("dashboard")), "Pas encore assez de demandes récentes")

    def test_demo_data_is_labelled_and_gives_way_to_real_data(self):
        with override_settings(PREVISIONS_DEMO=True):
            p = services.prevoir_besoins()
            self.assertTrue(p["demo"] and p["disponible"])
            self.assertEqual(len(p["categories"]), 5)
            self.client.force_login(self.association)
            self.assertContains(self.client.get(reverse("dashboard")), "Données de démonstration")
            self.historique([2, 2, 2])
            self.assertFalse(services.prevoir_besoins()["demo"])

    def test_only_associations_and_admins_get_it(self):
        admin = Utilisateur.objects.create_superuser("admin@example.com", PASSWORD, nom="Admin")
        api = APIClient()
        for user, attendu in ((self.association, True), (admin, True), (self.donor, False),
                              (self.beneficiary, False), (self.logistician, False)):
            api.force_authenticate(user)
            r = api.get(reverse("api:tableau_de_bord"))
            self.assertEqual("previsions" in r.json(), attendu)
            self.client.force_login(user)
            page = self.client.get(reverse("dashboard"))
            self.assertEqual("Prévision des besoins" in page.content.decode(), attendu)


# BF4 — besoins des associations

class NeedTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.need = self.create_need()

    def create_need(self, association=None, **extra):
        champs = {"categorie": self.category, "description": "Colis pour 5 familles", "quantite": 5,
                  "priorite": "ELEVEE", "localisation": "Tunis", **extra}
        return services.creer_besoin(association or self.association, **champs)

    def other_association(self):
        autre = self.create_user("association", "asso2@example.com")
        ProfilAssociation.objects.filter(utilisateur=autre).update(statut_verification="VERIFIEE")
        return autre

    def reserve(self, need=None, quantite=3, accept=True):
        don = self.create_donation()
        Don.objects.filter(pk=don.pk).update(quantite=quantite)
        reservation = services.reserver_don(don.pk, self.association, besoin=need or self.need)
        if accept:
            services.repondre_reservation(reservation.pk, "CONFIRMEE", self.donor)
        return don

    def receive(self, don):
        services.changer_statut_don(don.pk, "COLLECTE", self.donor)
        services.changer_statut_don(don.pk, "RECU", self.association)

    def cover(self, need=None):
        n = services.besoins_visibles(self.association).get(pk=(need or self.need).pk)
        return n.quantite_reservee, n.quantite_recue, n.quantite_restante, n.statut

    # --- couverture ---------------------------------------------------------
    def test_need_is_met_once_enough_is_received(self):
        self.assertEqual(self.cover(), (0, 0, 5, "ACTIF"))
        first = self.reserve()
        self.assertEqual(self.cover(), (3, 0, 2, "ACTIF"))
        self.receive(first)
        self.assertEqual(self.cover(), (3, 3, 2, "ACTIF"))
        self.receive(self.reserve())
        self.assertEqual(self.cover(), (6, 6, 0, "SATISFAIT"))
        notification = Notification.objects.get(destinataire=self.association, titre="Besoin satisfait")
        self.assertEqual(notification.lien, reverse("asso_besoin_detail", args=[self.need.pk]))
        services.changer_statut_don(first.pk, "DISTRIBUE", self.association)
        self.assertEqual(self.cover(), (6, 6, 0, "SATISFAIT"))

    def test_need_is_met_by_a_delivery_mission(self):
        don = self.reserve(quantite=5)
        mission = services.creer_mission(don.pk, self.association)
        for etape in ("ACCEPTE", "EN_ROUTE", "RECUPERE", "EN_LIVRAISON"):
            services.avancer_mission(mission.pk, etape, self.logistician)
        self.assertEqual(self.cover()[3], "ACTIF")
        services.avancer_mission(mission.pk, "LIVRE", self.logistician)
        self.assertEqual(self.cover(), (5, 5, 0, "SATISFAIT"))

    def test_refused_reservation_frees_the_need(self):
        don = self.reserve(quantite=5, accept=False)
        self.assertEqual(self.cover(), (5, 0, 0, "ACTIF"))
        services.repondre_reservation(don.reservations.get().pk, "REFUSEE", self.donor)
        self.assertEqual(self.cover(), (0, 0, 5, "ACTIF"))

    # --- règles de réservation ----------------------------------------------
    def test_reservation_rules(self):
        don = self.create_donation()
        autre_categorie = self.create_need(categorie=Categorie.objects.create(nom="Vêtements"))
        annule = self.create_need()
        services.changer_statut_besoin(annule.pk, "ANNULE", self.association)
        couvert = self.create_need()
        self.reserve(couvert, quantite=5, accept=False)
        for besoin in (autre_categorie, annule, couvert):
            with self.assertRaises(services.ActionRefusee):
                services.reserver_don(don.pk, self.association, besoin=besoin)
        with self.assertRaises(services.PermissionRefusee):
            services.reserver_don(don.pk, self.other_association(), besoin=self.need)
        self.set_pending(self.association)
        with self.assertRaises(services.PermissionRefusee):
            services.reserver_don(don.pk, self.association, besoin=self.need)
        don.refresh_from_db()
        self.assertEqual(don.statut, "DISPONIBLE")

    # --- modification et statut ---------------------------------------------
    def test_edit_rules(self):
        services.modifier_besoin(self.need.pk, self.association, quantite=8, priorite="URGENTE")
        self.need.refresh_from_db()
        self.assertEqual((self.need.quantite, self.need.priorite), (8, "URGENTE"))
        with self.assertRaises(services.PermissionRefusee):
            services.modifier_besoin(self.need.pk, self.other_association(), quantite=1)
        with self.assertRaises(services.ActionRefusee):
            services.modifier_besoin(self.need.pk, self.association, statut="SATISFAIT")
        self.reserve()
        with self.assertRaises(services.ActionRefusee):
            services.modifier_besoin(self.need.pk, self.association, categorie=Categorie.objects.create(nom="Maison"))
        services.changer_statut_besoin(self.need.pk, "ANNULE", self.association)
        with self.assertRaises(services.ActionRefusee):
            services.modifier_besoin(self.need.pk, self.association, quantite=2)

    def test_lowering_the_quantity_can_complete_the_need(self):
        self.receive(self.reserve())
        services.modifier_besoin(self.need.pk, self.association, quantite=3)
        self.assertEqual(self.cover()[3], "SATISFAIT")

    def test_status_changes(self):
        for code in ("SATISFAIT", "ACTIF", "ANNULE", "ACTIF"):
            self.assertEqual(services.changer_statut_besoin(self.need.pk, code, self.association).statut, code)
        services.changer_statut_besoin(self.need.pk, "ANNULE", self.association)
        with self.assertRaises(services.ActionRefusee):
            services.changer_statut_besoin(self.need.pk, "SATISFAIT", self.association)
        with self.assertRaises(services.PermissionRefusee):
            services.changer_statut_besoin(self.need.pk, "ACTIF", self.other_association())
        with self.assertRaises(services.PermissionRefusee):
            services.changer_statut_besoin(self.need.pk, "ACTIF", self.donor)

    # --- classement des dons ------------------------------------------------
    def test_donations_are_scored_for_the_remaining_quantity(self):
        self.reserve()  # reste 2 à trouver
        don = self.create_donation()
        Don.objects.filter(pk=don.pk).update(quantite=2)
        propose, = services.dons_pour_besoin(self.need)
        criteres = {c["cle"]: c["points"] for c in propose.criteres}
        self.assertEqual(propose.pk, don.pk)
        self.assertEqual((criteres["compatibilite"], criteres["quantite"]), (35, 10))  # « colis » en commun
        self.assertEqual(propose.score, sum(criteres.values()))

    # --- pages web ----------------------------------------------------------
    def test_web_pages(self):
        don = self.create_donation()
        self.client.force_login(self.association)
        self.assertContains(self.client.get(reverse("asso_besoins")), "0 / 5")
        url = reverse("asso_besoin_dons", args=[self.need.pk])
        self.assertContains(self.client.get(url), "Pourquoi ce score ?")
        detail = reverse("asso_besoin_detail", args=[self.need.pk])
        self.assertRedirects(self.client.post(url, {"don": don.pk}), detail)
        self.assertEqual(don.reservations.get().besoin, self.need)
        self.assertContains(self.client.get(detail), "En attente du donateur")
        self.assertRedirects(self.client.post(reverse("asso_besoin_modifier", args=[self.need.pk]), {
            "categorie": self.category.pk, "description": "Colis", "quantite": 3, "priorite": "FAIBLE",
            "localisation": "Sfax"}), detail)
        self.assertContains(self.client.get(url), "n'attend plus de don", html=False)  # 3 réservés sur 3
        self.post_action(self.association, "need", self.need.pk, "ANNULE")
        self.assertEqual(self.cover()[3], "ANNULE")
        self.assertRedirects(self.client.get(reverse("asso_besoin_modifier", args=[self.need.pk])), detail)

    def test_web_pages_are_private(self):
        noms = ("asso_besoin_detail", "asso_besoin_modifier", "asso_besoin_dons")
        self.client.force_login(self.other_association())
        for nom in noms:
            self.assertEqual(self.client.get(reverse(nom, args=[self.need.pk])).status_code, 404)
        self.assertNotContains(self.client.get(reverse("asso_besoins")), self.need.description)
        admin = Utilisateur.objects.create_superuser("admin@example.com", PASSWORD, nom="Admin")
        self.client.force_login(admin)
        for nom in noms:
            page = self.client.get(reverse(nom, args=[self.need.pk]))
            self.assertEqual(page.status_code, 200)
            self.assertNotContains(page, "Réserver pour ce besoin")

    # --- API ----------------------------------------------------------------
    def test_api_full_journey(self):
        api = APIClient()
        api.force_authenticate(self.association)
        r = api.post(reverse("api:besoins"), {"description": "Lait", "categorie": self.category.pk, "quantite": 3,
                                              "localisation": "Tunis", "priorite": "URGENTE"}, format="json")
        self.assertEqual((r.status_code, r.data["quantite_restante"], r.data["statut"]), (201, 3, "ACTIF"), r.data)
        pk = r.data["id"]
        liste = api.get(reverse("api:besoins"), {"statut": "ACTIF"}).data["results"]
        self.assertEqual([b["id"] for b in liste], [pk, self.need.pk])  # urgent d'abord
        r = api.patch(reverse("api:besoin_detail", args=[pk]), {"localisation": "Sfax"}, format="json")
        self.assertEqual((r.data["localisation"], r.data["priorite"]), ("Sfax", "URGENTE"))
        don = self.create_donation()
        r = api.get(reverse("api:besoin_dons_compatibles", args=[pk]))
        self.assertEqual(r.data[0]["id"], don.pk)
        self.assertIn("score", r.data[0])
        url = reverse("api:besoin_reserver", args=[pk])
        self.assertEqual(api.post(url, {"don": 999999}, format="json").status_code, 404)
        self.assertEqual(api.post(url, {"don": don.pk}, format="json").status_code, 201)
        self.assertEqual(api.post(url, {"don": self.create_donation().pk}, format="json").status_code, 400)
        detail = api.get(reverse("api:besoin_detail", args=[pk])).data
        self.assertEqual(detail["reservations"][0]["besoin"], {"id": pk, "description": "Lait"})
        r = api.post(reverse("api:besoin_statut", args=[pk]), {"statut": "SATISFAIT"}, format="json")
        self.assertEqual(r.data["statut"], "SATISFAIT")
        self.assertEqual(api.patch(reverse("api:besoin_detail", args=[pk]), {"quantite": 9}, format="json").status_code, 400)

    def test_api_is_private(self):
        api = APIClient()
        self.assertEqual(api.get(reverse("api:besoins")).status_code, 401)
        api.force_authenticate(self.donor)
        self.assertEqual(api.get(reverse("api:besoins")).status_code, 403)
        api.force_authenticate(self.other_association())
        self.assertEqual(api.get(reverse("api:besoins")).data["count"], 0)
        for nom in ("besoin_detail", "besoin_dons_compatibles"):
            self.assertEqual(api.get(reverse(f"api:{nom}", args=[self.need.pk])).status_code, 404)
        for nom in ("besoin_statut", "besoin_reserver"):
            self.assertEqual(api.post(reverse(f"api:{nom}", args=[self.need.pk]), {}, format="json").status_code, 404)


# BF12 — interface en français et en arabe

class MapTests(BaseTestCase):
    """Cartes des dons et des missions (BF9)."""
    def setUp(self):
        super().setUp()
        self.asso = self.create_user("association", "carte-asso@example.com", ville="Sfax",
                                     latitude=Decimal("34.7406"), longitude=Decimal("10.7603"))
        ProfilAssociation.objects.filter(utilisateur=self.asso).update(statut_verification="VERIFIEE")
        self.livreur = self.create_user("logistique", "carte-livreur@example.com")
        self.don = self.create_donation()
        Don.objects.filter(pk=self.don.pk).update(latitude=Decimal("36.812345"), longitude=Decimal("10.187654"))

    def carte(self, user, nom, *args, **params):
        self.client.force_login(user)
        response = self.client.get(reverse(nom, args=args), params)
        self.assertEqual(response.status_code, 200)
        return response.context["carte"]

    def creer_mission(self):
        reservation = services.reserver_don(self.don.pk, self.asso)
        services.repondre_reservation(reservation.pk, "CONFIRMEE", self.donor)
        return services.creer_mission(self.don.pk, self.asso)

    def test_donations_are_grouped_and_rounded(self):
        Don.objects.create(titre="</script><b>Pain", categorie=self.category, description="x", quantite=1, etat="Bon",
                           localisation="Tunis", donateur=self.donor, latitude=Decimal("36.8124"),
                           longitude=Decimal("10.1879"))
        self.create_donation()  # sans coordonnées
        carte = self.carte(self.asso, "dons_liste")
        self.assertEqual([p["type"] for p in carte["points"]], ["don", "moi"])
        self.assertEqual(carte["points"][0]["position"], [36.812, 10.188])
        self.assertEqual(len(carte["points"][0]["items"]), 2)
        self.assertEqual(carte["sans_position"], 1)
        page = self.client.get(reverse("dons_liste"))
        self.assertContains(page, 'id="carte"')
        self.assertNotContains(page, "</script><b>")

    def test_no_map_without_positions(self):
        Don.objects.update(latitude=None, longitude=None)
        self.assertIsNone(self.carte(self.asso, "dons_liste"))
        self.assertNotContains(self.client.get(reverse("dons_liste")), 'id="carte"')

    def test_mission_position_is_exact_only_once_accepted(self):
        mission = self.creer_mission()
        carte = self.carte(self.livreur, "missions")
        self.assertEqual([p["type"] for p in carte["points"]], ["collecte", "livraison"])
        self.assertEqual(carte["trajets"], [[[36.812, 10.188], [34.7406, 10.7603]]])
        services.avancer_mission(mission.pk, "ACCEPTE", self.livreur)
        carte = self.carte(self.livreur, "mission_detail", mission.pk)
        self.assertEqual(carte["points"][0]["position"], [36.812345, 10.187654])

    def test_mission_taken_by_another_driver_is_hidden(self):
        autre = self.create_user("logistique", "carte-autre@example.com")
        mission = self.creer_mission()
        url = reverse("mission_detail", args=[mission.pk])
        notification = autre.notifications.get(lien=url)
        self.client.force_login(autre)
        self.assertEqual(self.client.get(url).status_code, 200)  # encore libre

        services.avancer_mission(mission.pk, "ACCEPTE", self.livreur)
        response = self.client.get(url, follow=True)
        self.assertRedirects(response, reverse("missions"))
        self.assertContains(response, "assignée à un autre livreur")
        self.assertNotContains(response, self.don.titre)
        detail = self.client.get(reverse("notification_detail", args=[notification.pk]))
        self.assertNotIn("linked_mission", detail.context)
        self.assertEqual(self.client.get(reverse("mission_detail", args=[99999])).status_code, 404)

        admin = Utilisateur.objects.create_superuser(email="carte-admin@example.com", password=PASSWORD, nom="Admin")
        for user in (self.livreur, admin):
            self.client.force_login(user)
            self.assertEqual(self.client.get(url).status_code, 200)


class NearestDriverTests(BaseTestCase):
    """Distance du livreur au point de collecte (BF6)."""
    TUNIS, SFAX = (Decimal("36.8065"), Decimal("10.1815")), (Decimal("34.7406"), Decimal("10.7603"))

    def setUp(self):
        super().setUp()
        self.livreur = self.create_user("logistique", "proche@example.com", latitude=self.TUNIS[0], longitude=self.TUNIS[1])
        self.sans_position = self.mission(None, None)
        self.pres = self.mission(*self.TUNIS)
        self.loin = self.mission(*self.SFAX)  # la plus récente, mais la plus éloignée

    def mission(self, latitude, longitude):
        don = self.create_donation(status="RESERVE")
        Don.objects.filter(pk=don.pk).update(latitude=latitude, longitude=longitude)
        Reservation.objects.create(don=don, association=self.association, quantite=3, statut="CONFIRMEE")
        return services.creer_mission(don.pk, self.association)

    def test_free_missions_closest_first_on_web_and_api(self):
        attendu = [self.pres.pk, self.loin.pk, self.sans_position.pk]
        self.client.force_login(self.livreur)
        page = self.client.get(reverse("missions"))
        self.assertEqual([m.pk for m in page.context["missions"]], attendu)
        self.assertContains(page, "Collecte à 0,0 km de vous")
        self.assertEqual([m.pk for m in self.client.get(reverse("dashboard")).context["open_missions"]], attendu)
        api = APIClient()
        api.force_authenticate(self.livreur)
        resultats = api.get(reverse("api:missions")).data["results"]
        self.assertEqual([m["id"] for m in resultats], attendu)
        self.assertEqual(resultats[0]["distance_livreur_km"], 0.0)
        self.assertGreater(resultats[1]["distance_livreur_km"], 200)
        self.assertIsNone(resultats[2]["distance_livreur_km"])

    def test_driver_without_position_keeps_usual_order(self):
        self.client.force_login(self.logistician)
        page = self.client.get(reverse("missions"))
        self.assertEqual([m.pk for m in page.context["missions"]],
                         [self.loin.pk, self.pres.pk, self.sans_position.pk])
        self.assertNotContains(page, "km de vous")

    def test_distance_disappears_once_collected(self):
        for etape in ("ACCEPTE", "EN_ROUTE", "RECUPERE"):
            self.client.force_login(self.livreur)
            url = reverse("mission_detail", args=[self.loin.pk])
            self.assertContains(self.client.get(url), "Collecte à")
            services.avancer_mission(self.loin.pk, etape, self.livreur)
        self.assertNotContains(self.client.get(url), "Collecte à")

    def test_notification_gives_the_distance(self):
        def message(livreur, mission):
            return livreur.notifications.get(lien=reverse("mission_detail", args=[mission.pk])).message
        self.assertIn("(à 0,0 km de vous)", message(self.livreur, self.pres))
        self.assertNotIn("de vous", message(self.livreur, self.sans_position))
        self.assertNotIn("de vous", message(self.logistician, self.pres))


class LanguageTests(BaseTestCase):
    def tearDown(self):
        activate("fr")  # le client de test laisse active la langue de la dernière requête
        super().tearDown()

    def use_arabic(self):
        return self.client.post(reverse("set_language"), {"language": "ar", "next": reverse("login")})

    def test_french_by_default(self):
        page = self.client.get(reverse("login"), headers={"accept-language": "en-US,en"})
        self.assertContains(page, '<html lang="fr" dir="ltr">')
        self.assertContains(page, "Se connecter")
        self.assertNotContains(page, 'id="textes-js"')

    def test_switch_to_arabic_and_back(self):
        self.assertRedirects(self.use_arabic(), reverse("login"))
        page = self.client.get(reverse("login"))
        self.assertContains(page, '<html lang="ar" dir="rtl">')
        self.assertContains(page, "كلمة المرور")
        self.assertContains(page, 'id="textes-js"')
        self.assertNotContains(page, "Se connecter")
        self.client.post(reverse("set_language"), {"language": "fr", "next": "/"})
        self.assertContains(self.client.get(reverse("login")), "Se connecter")

    def test_switch_never_redirects_to_another_site(self):
        r = self.client.post(reverse("set_language"), {"language": "ar", "next": "https://evil.example/"})
        self.assertEqual(r.url, "/")

    def test_browser_language_is_used_without_a_choice(self):
        page = self.client.get(reverse("home"), headers={"accept-language": "ar-TN,ar;q=0.9"})
        self.assertContains(page, 'dir="rtl"')

    def test_choice_survives_login_and_translates_the_menu(self):
        self.use_arabic()
        self.client.post(reverse("login"), {"email": self.donor.email, "mot_de_passe": PASSWORD})
        page = self.client.get(reverse("dashboard"))
        for texte in ("لوحة التحكم", "تبرعاتي", "متبرع", "تسجيل الخروج"):
            self.assertContains(page, texte)

    def test_public_pages_and_errors_in_arabic(self):
        self.use_arabic()
        for nom in ("home", "register", "mot_de_passe_oublie"):
            self.assertContains(self.client.get(reverse(nom)), 'dir="rtl"')
        self.assertContains(self.client.get(reverse("reinitialiser_mot_de_passe", args=reset_link_args(self.donor))),
                            "كلمة المرور الجديدة")
        page = self.client.post(reverse("login"), {"email": self.donor.email, "mot_de_passe": "faux"})
        self.assertContains(page, "البريد الإلكتروني أو كلمة المرور غير صحيحة.")
        with override("ar"):
            obligatoire = gettext("This field is required.")  # texte fourni par Django
        self.assertNotEqual(obligatoire, "This field is required.")
        self.assertContains(self.client.post(reverse("login"), {"email": ""}), obligatoire)

    def test_registration_in_arabic_stores_the_role_code(self):
        self.use_arabic()
        self.client.post(reverse("register"), {
            "nom": "Amel", "email": "amel@example.com", "telephone": "20000000", "ville": "Tunis",
            "role": "beneficiaire", "mot_de_passe": PASSWORD, "confirmation": PASSWORD})
        self.assertEqual(Utilisateur.objects.get(email="amel@example.com").role, "beneficiaire")

    def assertAllArabic(self, page):
        """Aucun mot français connu (msgid traduit) ne reste comme texte de la page."""
        import re
        from .management.commands.traductions import chemin_po, lire_po
        html = re.sub(r"<(script|style|datalist)\b.*?</\1>|<!--.*?-->|<button class=\"lang-btn.*?</button>", "",
                      page.content.decode(), flags=re.S)
        textes = {t.strip() for t in re.findall(r">([^<>]+)<", html)}
        restes = textes & {k for k, v in lire_po(chemin_po("ar")).items() if k and k != v}
        self.assertEqual(restes, set())

    def test_donor_pages_in_arabic(self):
        self.set_langue("ar", self.donor)
        don = self.create_donation()
        reserve = self.create_donation()
        services.reserver_don(reserve.pk, self.association)
        self.client.force_login(self.donor)
        self.use_arabic()
        for nom, args, attendu in (
            ("dashboard", [], "آخر تبرعاتي"), ("mes_dons", [], "متاح"), ("don_nouveau", [], "عنوان التبرع"),
            ("don_detail", [don.pk], "مواد غذائية"), ("don_detail", [reserve.pk], "الحجز رقم"),
            ("don_modifier", [don.pk], "حفظ التعديلات"), ("reservations", [], "قبول"), ("impact", [], "الأثر الاجتماعي"),
            ("profil", [], "كلمة المرور الحالية"), ("notifications_list", [], "إشعاراتي"),
            ("signalement_nouveau", [], "إرسال البلاغ"),
        ):
            with self.subTest(page=nom, args=args):
                page = self.client.get(reverse(nom, args=args))
                self.assertContains(page, attendu)
                self.assertAllArabic(page)

    def test_beneficiary_pages_in_arabic(self):
        self.client.force_login(self.beneficiary)
        self.use_arabic()
        self.assertContains(self.client.post(reverse("demande_nouvelle"), {
            "categorie": self.category.pk, "titre": "Lait", "description": "Pour bébé", "quantite": 2,
            "motif": "Naissance", "priorite": "URGENTE", "localisation": "Tunis"}, follow=True), "تم إرسال طلبك")
        demande = DemandeAide.objects.get(titre="Lait")
        refusee = self.create_request("REFUSE")
        for nom, args, attendu in (
            ("dashboard", [], "طلباتي الأخيرة"), ("mes_demandes", [], "عاجلة"), ("demande_nouvelle", [], "إرسال الطلب"),
            ("demande_detail", [demande.pk], "تم تقديم الطلب"), ("demande_detail", [refusee.pk], "تم رفض هذا الطلب"),
            ("demande_modifier", [demande.pk], "حفظ التعديلات"),
        ):
            with self.subTest(page=nom, args=args):
                page = self.client.get(reverse(nom, args=args))
                self.assertContains(page, attendu)
                self.assertAllArabic(page)

    def check_arabic_pages(self, pages):
        for nom, args, attendu in pages:
            with self.subTest(page=nom, args=args):
                page = self.client.get(reverse(nom, args=args))
                self.assertContains(page, attendu)
                self.assertAllArabic(page)

    def test_association_pages_in_arabic(self):
        self.set_langue("ar", self.association)
        self.create_donation()
        demande = self.create_request("VALIDE")
        DemandeAide.objects.filter(pk=demande.pk).update(association=self.association)
        self.create_request("EN_ATTENTE")
        besoin = services.creer_besoin(
            self.association, categorie=self.category, description="Colis", quantite=5, priorite="ELEVEE",
            localisation="Tunis")
        reserve = self.create_donation()
        services.reserver_don(reserve.pk, self.association, besoin=besoin)
        recu = self.create_donation("COLLECTE")
        Reservation.objects.create(don=recu, association=self.association, quantite=3, statut="CONFIRMEE")
        services.changer_statut_don(recu.pk, "RECU", self.association)
        self.client.force_login(self.association)
        self.use_arabic()
        self.check_arabic_pages((
            ("dashboard", [], "توقعات الاحتياجات"), ("asso_demandes", [], "تأكيد الرفض"),
            ("asso_demande_dons", [demande.pk], "لماذا هذه النتيجة"), ("asso_besoins", [], "احتياج جديد"),
            ("asso_besoin_nouveau", [], "وصف الاحتياج"), ("asso_besoin_detail", [besoin.pk], "في انتظار المتبرع"),
            ("asso_besoin_modifier", [besoin.pk], "تعديل الاحتياج"), ("asso_besoin_dons", [besoin.pk], "حجز لهذا الاحتياج"),
            ("dons_liste", [], "كل الفئات"), ("asso_stock", [], "مواد غذائية (تبرعات مستلمة)"),
            ("asso_distribution", [], "في انتظار تأكيد المتبرع"),
        ))

    def test_logistics_pages_in_arabic(self):
        self.set_langue("ar", self.logistician)
        don = self.create_donation()
        reservation = services.reserver_don(don.pk, self.association)
        services.repondre_reservation(reservation.pk, "CONFIRMEE", self.donor)
        mission = services.creer_mission(don.pk, self.association)
        self.client.force_login(self.logistician)
        self.use_arabic()
        self.check_arabic_pages((
            ("dashboard", [], "المهام المتاحة"), ("missions", [], "المهمة رقم"),
            ("mission_detail", [mission.pk], "قبول المهمة"),
        ))

    def test_admin_pages_in_arabic(self):
        admin = Utilisateur.objects.create_superuser("admin@example.com", PASSWORD, nom="Admin")
        self.set_pending(self.association)
        Signalement.objects.create(auteur=self.donor, motif="Colis abîmé", don=self.create_donation())
        self.client.force_login(admin)
        self.use_arabic()
        self.check_arabic_pages((
            ("dashboard", [], "نظرة عامة على نشاط المنصة"), ("admin_utilisateurs", [], "حظر"),
            ("admin_associations", [], "تأكيد التحقق"), ("admin_categories", [], "إضافة فئة"),
            ("admin_signalements", [], "تولّي المعالجة"),
        ))
        page = self.client.post(reverse("admin_toggle_categorie", args=[self.category.pk]), follow=True)
        self.assertContains(page, "تم تعطيل فئة «مواد غذائية».")

    def set_langue(self, langue, *users):
        for user in users:
            services.definir_langue(user, langue)

    def test_account_language_follows_the_switch_login_and_registration(self):
        langue = lambda: Utilisateur.objects.get(pk=self.donor.pk).langue  # noqa: E731
        identifiants = {"email": self.donor.email, "mot_de_passe": PASSWORD}
        self.assertEqual(langue(), "")
        self.client.post(reverse("login"), identifiants)
        self.assertEqual(langue(), "fr")
        self.use_arabic()
        self.assertEqual(langue(), "ar")
        self.client.post(reverse("set_language"), {"language": "xx"})
        self.assertEqual(langue(), "ar")
        # Autre navigateur, sans choix : le site prend la langue du compte.
        autre = self.client_class()
        autre.post(reverse("login"), identifiants)
        self.assertContains(autre.get(reverse("dashboard")), 'dir="rtl"')
        # Navigateur où le français a été choisi : c'est ce choix qui compte.
        autre = self.client_class()
        autre.post(reverse("set_language"), {"language": "fr"})
        autre.post(reverse("login"), identifiants)
        self.assertEqual(langue(), "fr")
        nouveau = self.client_class()
        nouveau.post(reverse("set_language"), {"language": "ar"})
        nouveau.post(reverse("register"), {
            "nom": "Amel", "email": "amel@example.com", "telephone": "20000000", "ville": "Tunis",
            "role": "beneficiaire", "mot_de_passe": PASSWORD, "confirmation": PASSWORD})
        self.assertEqual(Utilisateur.objects.get(email="amel@example.com").langue, "ar")

    def test_api_language(self):
        from rest_framework.test import APIClient
        api = APIClient()
        r = api.post(reverse("api:register"), {"nom": "A", "email": "a@example.com", "password": PASSWORD,
                                               "role": "donateur", "langue": "ar"}, format="json")
        self.assertEqual((r.status_code, r.data["user"]["langue"]), (201, "ar"))
        api.force_authenticate(self.donor)
        self.assertEqual(api.patch(reverse("api:me"), {"langue": "ar"}, format="json").data["langue"], "ar")
        self.assertEqual(api.patch(reverse("api:me"), {"langue": "xx"}, format="json").status_code, 400)

    def test_notifications_use_the_recipient_language(self):
        """Auteur en français, destinataire en arabe, et l'inverse."""
        self.set_langue("ar", self.donor)
        don = self.create_donation()
        Don.objects.filter(pk=don.pk).update(titre="Remise de 50 % (lot)")
        with override("fr"):
            reservation = services.reserver_don(don.pk, self.association)
        notif = self.donor.notifications.get()
        self.assertEqual(notif.titre, "تم حجز التبرع: Remise de 50 % (lot)")
        self.assertIn("الكمية: 3", notif.message)
        courriel = mail.outbox[-1]
        self.assertIn(notif.titre, courriel.subject)
        self.assertTrue(courriel.body.startswith("مرحبًا donor،"))
        self.assertIn("فريق Rahma Connect", courriel.body)
        with override("ar"):
            services.repondre_reservation(reservation.pk, "CONFIRMEE", self.donor)
        self.assertEqual(self.association.notifications.first().titre, "Réservation acceptée")
        self.assertTrue(mail.outbox[-1].body.startswith("Bonjour association,"))

    def test_each_recipient_gets_their_own_language(self):
        autre = self.create_user("association", "autre@example.com")
        ProfilAssociation.objects.filter(utilisateur=autre).update(statut_verification="VERIFIEE")
        self.set_langue("ar", autre)
        services.publier_don(self.donor, titre="Pain", categorie=self.category, description="d", quantite=1,
                             etat="Bon", localisation="Tunis")
        self.assertIn("· Alimentation ·", self.association.notifications.get().message)
        self.assertIn("· مواد غذائية ·", autre.notifications.get().message)

    def test_whole_journey_notifies_in_arabic(self):
        """Aucune notification du parcours complet ne reste en français."""
        admin = Utilisateur.objects.create_superuser("admin@example.com", PASSWORD, nom="Admin")
        self.set_langue("ar", admin, self.donor, self.association, self.beneficiary, self.logistician)
        services.verifier_association(self.association.profil_association.pk, admin, "REFUSEE")
        services.verifier_association(self.association.profil_association.pk, admin, "VERIFIEE")
        demande = services.soumettre_demande(
            self.beneficiary, titre="T", categorie=self.category, description="d", quantite=3, motif="m",
            priorite="URGENTE", localisation="Tunis")
        don = services.publier_don(self.donor, titre="T", categorie=self.category, description="d", quantite=3,
                                   etat="Bon", localisation="Tunis")
        services.traiter_demande(demande.pk, "VALIDE", self.association)
        reservation = services.reserver_don(don.pk, self.association, demande=demande)
        services.repondre_reservation(reservation.pk, "CONFIRMEE", self.donor)
        mission = services.creer_mission(don.pk, self.association)
        for code in ("ACCEPTE", "EN_ROUTE", "RECUPERE", "EN_LIVRAISON", "LIVRE"):
            services.avancer_mission(mission.pk, code, self.logistician)
        services.confirmer_reception_demande(demande.pk, self.beneficiary)
        services.changer_statut_don(don.pk, "DISTRIBUE", self.association)
        signalement = services.creer_signalement(self.donor, motif="m", don=don)
        services.traiter_signalement(signalement.pk, admin, "EN_COURS")
        services.traiter_signalement(signalement.pk, admin, "TRAITE")
        textes = [t for n in Notification.objects.all() for t in (n.titre, n.message)]
        self.assertGreater(len(textes), 30)
        for texte in textes:
            with self.subTest(texte=texte):
                self.assertRegex(texte, "[\u0600-\u06ff]")
                self.assertNotRegex(texte.replace(don.ref, ""), "(?i)\\b(don|votre|demande|mission|stock|le|la)\\b")

    def test_reset_email_uses_the_account_language(self):
        self.set_langue("ar", self.donor)
        self.client.post(reverse("mot_de_passe_oublie"), {"email": self.donor.email})
        courriel = mail.outbox[-1]
        self.assertIn("إعادة تعيين كلمة المرور", courriel.subject)
        self.assertRegex(courriel.body, r"https?://testserver/reinitialisation-mot-de-passe/\S+/")

    def test_refused_action_message_and_stored_history(self):
        don = self.create_donation("COLLECTE")
        self.client.force_login(self.donor)
        self.use_arabic()
        page = self.client.get(reverse("don_modifier", args=[don.pk]), follow=True)
        self.assertContains(page, "لا يمكن تعديل تبرع تم حجزه أو جمعه أو إلغاؤه.")
        # La base garde les commentaires en français, quelle que soit la langue de l'auteur.
        self.client.post(reverse("don_nouveau"), {
            "categorie": self.category.pk, "titre": "Pain", "description": "Frais", "quantite": 1, "etat": "Frais",
            "localisation": "Tunis"})
        don = Don.objects.get(titre="Pain")
        self.assertEqual((don.etat, services.historique(don).get().commentaire), ("Frais", "Publication du don"))

    def test_database_texts_are_translated_only_when_known(self):
        from .templatetags.ui import commentaire, traduit
        with override("ar"):
            self.assertEqual(traduit("Vêtements"), "ملابس")
            self.assertEqual(traduit("Jouets"), "Jouets")
            self.assertEqual(commentaire("Réservation #12 acceptée"), "تم قبول الحجز رقم 12")
            self.assertEqual(commentaire("Motif écrit à la main"), "Motif écrit à la main")
            self.assertEqual(commentaire(""), "")
        self.assertEqual(commentaire("Réservation #12 acceptée"), "Réservation #12 acceptée")

    def test_edit_form_keeps_the_donation_deadline(self):
        """<input type="date"> n'accepte que AAAA-MM-JJ : sinon le champ est vide et la date est effacée."""
        don = self.create_donation()
        limite = timezone.localdate() + timedelta(days=10)
        Don.objects.filter(pk=don.pk).update(date_limite=limite)
        self.client.force_login(self.donor)
        for langue in ("fr", "ar"):
            self.client.post(reverse("set_language"), {"language": langue})
            self.assertContains(self.client.get(reverse("don_modifier", args=[don.pk])), f'value="{limite:%Y-%m-%d}"')

    def test_translations_are_complete_and_compiled(self):
        import re
        from .context_processors import TEXTES_JS
        from .management.commands.traductions import CORE, LANGUES, chemin_po, compiler, lire_po, textes_du_code
        textes = textes_du_code()
        self.assertIn("Se connecter", textes)       # template
        self.assertIn("Bienvenue %(nom)s !", textes)  # Python
        for langue in LANGUES:
            entrees = lire_po(chemin_po(langue))
            self.assertEqual([t for t in textes if not entrees.get(t)], [], "Textes sans traduction")
            for source, traduction in entrees.items():
                if source:
                    self.assertEqual(sorted(re.findall(r"%\(\w+\)s", source)),
                                     sorted(re.findall(r"%\(\w+\)s", traduction)), source)
            self.assertEqual(chemin_po(langue).with_suffix(".mo").read_bytes(), compiler(entrees),
                             "Lancer : python manage.py traductions")
        js = (CORE / "static/core/js/app.js").read_text(encoding="utf-8")
        self.assertEqual(set(re.findall(r'\bt\("([^"]+)"\)', js)) - {"texte français"}, {str(t) for t in TEXTES_JS})


# BF10 — tableaux de bord, BF13 — impact social

class DashboardImpactTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.admin = Utilisateur.objects.create_superuser("admin@example.com", PASSWORD, nom="Admin")
        self.clothes = Categorie.objects.create(nom="Vêtements")
        # 1) Don distribué par l'association (3 articles).
        self.distribue = self.create_donation(status="DISTRIBUE")
        # 2) Don livré pour une demande dont le bénéficiaire a confirmé la réception (5 articles).
        self.pour_demande = self.create_donation(status="RECU")
        Don.objects.filter(pk=self.pour_demande.pk).update(quantite=5, categorie=self.clothes)
        self.demande_recue = self.create_request("RECU")
        DemandeAide.objects.filter(pk=self.demande_recue.pk).update(association=self.association)
        Reservation.objects.create(don=self.pour_demande, association=self.association,
                                   demande=self.demande_recue, quantite=5, statut="CONFIRMEE")
        # 3) Don reçu en stock, pas encore distribué : ne compte pas.
        self.en_stock = self.create_donation(status="RECU")
        Reservation.objects.create(don=self.en_stock, association=self.association, quantite=3, statut="CONFIRMEE")
        # 4) Don encore disponible.
        self.create_donation()
        Mission.objects.create(don=self.pour_demande, association=self.association, point_collecte="A",
                               point_livraison="B", statut="LIVRE", livreur=self.logistician,
                               date_livraison=timezone.now())

    def test_impact_counts_only_donations_that_reached_beneficiaries(self):
        chiffres = services.impact()
        self.assertEqual(chiffres["dons_redistribues"], 2)
        self.assertEqual(chiffres["unites_distribuees"], 8)
        self.assertEqual(chiffres["repas_sauves"], 3)  # les 5 vêtements ne comptent pas
        self.assertEqual(chiffres["beneficiaires_aides"], 1)
        self.assertEqual(chiffres["demandes_satisfaites"], 1)
        self.assertEqual(chiffres["livraisons"], 1)
        self.assertEqual(chiffres["par_categorie"],
                         [{"label": "Vêtements", "value": 5}, {"label": "Alimentation", "value": 3}])
        # Une deuxième aide reçue par la même personne ne la compte pas deux fois.
        self.create_request("RECU")
        self.assertEqual(services.impact()["beneficiaires_aides"], 1)

    def values(self, user):
        return {i["cle"]: i["value"] for i in services.tableau_de_bord(user)["indicateurs"]}

    def test_donor_dashboard(self):
        self.assertEqual(self.values(self.donor),
                         {"mes_dons": 4, "en_attente": 1, "en_livraison": 0, "distribues": 2})
        tableau = services.tableau_de_bord(self.donor)
        self.assertEqual(tableau["impact"], {"beneficiaires_aides": 1, "dons_redistribues": 2})
        par_statut = {i["label"]: i["value"] for i in tableau["graphiques"][0]["items"]}
        self.assertEqual(par_statut, {"Disponible": 1, "Reçu": 2, "Distribué": 1})
        # Un autre donateur ne voit pas ces chiffres.
        self.assertEqual(self.values(self.create_user("donateur", "d2@example.com"))["mes_dons"], 0)

    def test_beneficiary_dashboard(self):
        self.create_request("VALIDE")
        self.create_request("EN_LIVRAISON")
        self.assertEqual(self.values(self.beneficiary),
                         {"mes_demandes": 3, "validees": 1, "en_cours": 1, "aides_recues": 1})

    def test_association_dashboard_and_low_stock_alert(self):
        Stock.objects.create(association=self.association, nom="Riz", categorie=self.category,
                             quantite_actuelle=2, stock_min=5)
        Stock.objects.create(association=self.association, nom="Pâtes", categorie=self.category,
                             quantite_actuelle=10, stock_min=5)
        Besoin.objects.create(association=self.association, categorie=self.category, description="Lait",
                              quantite=4, localisation="Tunis")
        self.create_request("EN_ATTENTE")
        values = self.values(self.association)
        self.assertEqual(values["besoins_actifs"], 1)
        self.assertEqual(values["dons_recus"], 2)
        self.assertEqual(values["beneficiaires"], 1)
        self.assertEqual(values["stock"], 12)
        self.assertEqual(values["stocks_faibles"], 1)
        self.assertEqual(values["demandes_en_attente"], 1)
        stock = services.tableau_de_bord(self.association)["graphiques"][0]
        self.assertEqual([(i["label"], i["pct"], i["alerte"]) for i in stock["items"]],
                         [("Pâtes", 100, False), ("Riz", 20, True)])
        # Une autre association part de zéro ; non vérifiée, elle ne voit pas les demandes en attente.
        autre = self.create_user("association", "a2@example.com")
        self.assertEqual(self.values(autre)["dons_recus"], 0)
        self.assertEqual(self.values(autre)["demandes_en_attente"], 0)

    def test_logistics_dashboard_counts_deliveries_by_month(self):
        Mission.objects.create(don=self.distribue, point_collecte="A", point_livraison="B")
        values = self.values(self.logistician)
        self.assertEqual(values, {"missions": 1, "terminees": 1, "en_cours": 0, "a_venir": 1})
        mois = services.tableau_de_bord(self.logistician)["graphiques"][0]
        self.assertEqual(len(mois["items"]), 6)
        self.assertEqual(mois["items"][-1]["value"], 1)  # mois courant
        self.assertEqual(mois["total"], 1)

    def test_admin_dashboard(self):
        values = self.values(self.admin)
        self.assertEqual(values["utilisateurs"], 5)
        self.assertEqual(values["associations"], 1)
        self.assertEqual(values["dons"], 4)
        self.assertEqual(values["livraisons"], 1)
        tableau = services.tableau_de_bord(self.admin)
        self.assertEqual(tableau["graphiques"][0]["items"][-1]["value"], 4)  # dons publiés ce mois-ci
        self.assertEqual(tableau["impact"]["dons_redistribues"], 2)

    def test_pages_render_for_every_role(self):
        for user in (self.donor, self.beneficiary, self.association, self.logistician, self.admin):
            self.client.force_login(user)
            r = self.client.get(reverse("dashboard"))
            self.assertEqual(r.status_code, 200, user.role)
            self.assertContains(r, "chart-card")
            r = self.client.get(reverse("impact"))
            self.assertContains(r, "Bénéficiaires aidés")
            self.assertContains(r, "Repas sauvés (estimation)")
            self.assertContains(r, 'href="/impact/"')  # lien dans le menu
        self.client.logout()
        self.assertEqual(self.client.get(reverse("impact")).status_code, 302)

    def test_api_matches_web(self):
        api = APIClient()
        api.force_authenticate(self.donor)
        r = api.get(reverse("api:tableau_de_bord"))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data, services.tableau_de_bord(self.donor))
        r = api.get(reverse("api:impact"))
        self.assertEqual((r.data["dons_redistribues"], r.data["livraisons"]), (2, 1))
        self.assertEqual(len(r.data["indicateurs"]), 5)
        self.assertEqual(APIClient().get(reverse("api:impact")).status_code, 401)


class WorkflowTests(BaseTestCase):
    def test_association_can_accept_or_refuse_requests(self):
        accepted = self.create_request("EN_ATTENTE")
        refused = self.create_request("EN_ATTENTE")

        self.post_action(self.association, "request", accepted.pk, "VALIDE")
        self.post_action(self.association, "request", refused.pk, "REFUSE", motif_refus="Hors zone")

        accepted.refresh_from_db()
        refused.refresh_from_db()
        self.assertEqual(accepted.statut, "VALIDE")
        self.assertEqual(accepted.association, self.association)
        self.assertEqual(refused.statut, "REFUSE")
        self.assertEqual(Notification.objects.filter(destinataire=self.beneficiary).count(), 2)

    def test_beneficiary_can_confirm_receipt(self):
        help_request = self.create_request("EN_LIVRAISON")
        self.post_action(self.beneficiary, "request", help_request.pk, "RECU")
        help_request.refresh_from_db()
        self.assertEqual(help_request.statut, "RECU")

    def test_other_beneficiary_cannot_confirm_receipt(self):
        help_request = self.create_request("EN_LIVRAISON")
        other = self.create_user("beneficiaire", "other-b@example.com")
        self.post_action(other, "request", help_request.pk, "RECU")
        help_request.refresh_from_db()
        self.assertEqual(help_request.statut, "EN_LIVRAISON")

    def test_donor_can_accept_or_reject_reservation(self):
        accepted_donation = self.create_donation("RESERVE")
        refused_donation = self.create_donation("RESERVE")
        accepted = Reservation.objects.create(don=accepted_donation, association=self.association, quantite=3)
        refused = Reservation.objects.create(don=refused_donation, association=self.association, quantite=3)

        self.post_action(self.donor, "reservation", accepted.pk, "CONFIRMEE")
        self.post_action(self.donor, "reservation", refused.pk, "REFUSEE")

        accepted.refresh_from_db()
        refused.refresh_from_db()
        refused_donation.refresh_from_db()
        self.assertEqual(accepted.statut, "CONFIRMEE")
        self.assertEqual(refused.statut, "REFUSEE")
        self.assertEqual(refused_donation.statut, "DISPONIBLE")

    def test_full_donation_lifecycle_is_traced(self):
        donation = self.create_donation()

        self.post_action(self.association, "donation", donation.pk, "RESERVE")
        donation.refresh_from_db()
        self.assertEqual(donation.statut, "RESERVE")
        reservation = Reservation.objects.get(don=donation)

        self.post_action(self.donor, "reservation", reservation.pk, "CONFIRMEE")
        self.post_action(self.donor, "donation", donation.pk, "COLLECTE")
        self.post_action(self.association, "donation", donation.pk, "RECU")
        self.post_action(self.association, "donation", donation.pk, "DISTRIBUE")

        donation.refresh_from_db()
        self.assertEqual(donation.statut, "DISTRIBUE")
        statuts = list(services.historique(donation).values_list("nouveau_statut", flat=True))
        self.assertEqual(statuts, ["RESERVE", "COLLECTE", "RECU", "DISTRIBUE"])

    def test_donation_cannot_be_reserved_twice(self):
        donation = self.create_donation()
        other_asso = self.create_user("association", "asso2@example.com")
        ProfilAssociation.objects.filter(utilisateur=other_asso).update(statut_verification="VERIFIEE")
        services.reserver_don(donation.pk, self.association)
        with self.assertRaises(services.ActionRefusee):
            services.reserver_don(donation.pk, other_asso)
        self.assertEqual(Reservation.objects.filter(don=donation).count(), 1)

    def test_donor_cannot_cancel_someone_elses_donation(self):
        donation = self.create_donation()
        other = self.create_user("donateur", "other-d@example.com")
        with self.assertRaises(services.PermissionRefusee):
            services.changer_statut_don(donation.pk, "ANNULE", other)

    def test_association_can_create_mission_after_donor_confirms(self):
        donation = self.create_donation("RESERVE")
        Reservation.objects.create(don=donation, association=self.association, quantite=3, statut="CONFIRMEE")

        self.post_action(self.association, "mission", donation.pk, "CREE")

        mission = Mission.objects.get(don=donation)
        self.assertEqual(mission.statut, "CREE")
        self.assertEqual(mission.association, self.association)
        self.assertEqual(mission.point_livraison, "Tunis")
        self.assertTrue(Notification.objects.filter(destinataire=self.logistician).exists())

    def test_delivery_actions_update_mission_and_donation(self):
        donation = self.create_donation("RESERVE")
        mission = Mission.objects.create(
            don=donation, association=self.association,
            point_collecte="Tunis", point_livraison="Tunis",
        )

        for code in ("ACCEPTE", "EN_ROUTE", "RECUPERE"):
            self.post_action(self.logistician, "delivery", mission.pk, code)
        donation.refresh_from_db()
        self.assertEqual(donation.statut, "COLLECTE")
        for code in ("EN_LIVRAISON", "LIVRE"):
            self.post_action(self.logistician, "delivery", mission.pk, code)

        mission.refresh_from_db()
        donation.refresh_from_db()
        self.assertEqual(mission.statut, "LIVRE")
        self.assertEqual(mission.livreur, self.logistician)
        self.assertIsNotNone(mission.date_livraison)
        self.assertEqual(donation.statut, "RECU")

    def test_wrong_role_action_is_refused(self):
        help_request = self.create_request("EN_ATTENTE")
        self.post_action(self.donor, "request", help_request.pk, "VALIDE")
        help_request.refresh_from_db()
        self.assertEqual(help_request.statut, "EN_ATTENTE")
        self.assertFalse(HistoriqueStatut.objects.filter(objet_type="demande", objet_id=help_request.pk).exists())


class ApiAuthTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.api = APIClient()

    def login(self, email="donor@example.com", password=PASSWORD):
        return self.api.post(reverse("api:login"), {"email": email, "password": password}, format="json")

    def test_jwt_login_returns_tokens_and_user(self):
        response = self.login(email="DONOR@example.com")
        self.assertEqual(response.status_code, 200)
        self.assertIn("access", response.data)
        self.assertIn("refresh", response.data)
        self.assertEqual(response.data["user"]["role"], "donateur")

    def test_jwt_login_wrong_password(self):
        self.assertEqual(self.login(password="wrong").status_code, 401)

    def test_blocked_user_gets_no_token(self):
        self.donor.is_active = False
        self.donor.save()
        self.assertEqual(self.login().status_code, 401)

    def test_me_requires_token(self):
        self.assertEqual(self.api.get(reverse("api:me")).status_code, 401)
        access = self.login().data["access"]
        self.api.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
        response = self.api.get(reverse("api:me"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["email"], self.donor.email)

    def test_me_cannot_change_role(self):
        access = self.login().data["access"]
        self.api.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
        self.api.patch(reverse("api:me"), {"role": "admin", "ville": "Sousse"}, format="json")
        self.donor.refresh_from_db()
        self.assertEqual(self.donor.role, "donateur")
        self.assertEqual(self.donor.ville, "Sousse")

    def test_logout_blacklists_refresh_token(self):
        tokens = self.login().data
        self.api.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
        self.assertEqual(self.api.post(reverse("api:logout"), {"refresh": tokens["refresh"]}, format="json").status_code, 205)
        response = self.api.post(reverse("api:token_refresh"), {"refresh": tokens["refresh"]}, format="json")
        self.assertEqual(response.status_code, 401)

    def test_categories_are_public(self):
        Categorie.objects.create(nom="Inactive", active=False)
        response = self.api.get(reverse("api:categories"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual([c["nom"] for c in response.data], ["Alimentation"])


class SeedTests(TestCase):
    def test_seed_is_idempotent(self):
        call_command("seed", "--demo", verbosity=0, stdout=open("nul" if __import__("os").name == "nt" else "/dev/null", "w"))
        call_command("seed", "--demo", verbosity=0, stdout=open("nul" if __import__("os").name == "nt" else "/dev/null", "w"))
        self.assertEqual(Categorie.objects.count(), 5)
        self.assertEqual(Utilisateur.objects.filter(email__endswith="@demo.tn").count(), 6)
        self.assertEqual(Don.objects.count(), 7)
        self.assertTrue(ProfilAssociation.objects.get(utilisateur__email="association@demo.tn").est_verifiee)

    def test_demo_includes_completed_stories_for_impact(self):
        devnull = open("nul" if __import__("os").name == "nt" else "/dev/null", "w")
        call_command("seed", "--demo", verbosity=0, stdout=devnull)
        chiffres = services.impact()
        self.assertEqual(chiffres["beneficiaires_aides"], 1)
        self.assertEqual(chiffres["dons_redistribues"], 2)
        self.assertEqual(chiffres["unites_distribuees"], 18)
        self.assertEqual(chiffres["livraisons"], 1)
        demande = DemandeAide.objects.get(titre="Colis alimentaire pour ma famille")
        self.assertEqual(demande.statut, "RECU")
        self.assertEqual(
            [h.nouveau_statut for h in services.historique(demande)],
            ["EN_ATTENTE", "VALIDE", "DON_TROUVE", "EN_LIVRAISON", "RECU"],
        )
        # Le don distribué est entré puis sorti du stock de l'association.
        couvertures = Don.objects.get(titre__startswith="Couvertures en laine")
        self.assertEqual(MouvementStock.objects.filter(don=couvertures).count(), 2)

    def test_completed_stories_are_added_to_an_existing_demo_database(self):
        # Base déjà remplie avant cette fonctionnalité : seuls les deux dons terminés s'ajoutent.
        devnull = open("nul" if __import__("os").name == "nt" else "/dev/null", "w")
        call_command("seed", "--demo", verbosity=0, stdout=devnull)
        Don.objects.filter(titre__contains="(démo").delete()
        DemandeAide.objects.filter(titre="Colis alimentaire pour ma famille").delete()
        call_command("seed", "--demo", verbosity=0, stdout=devnull)
        call_command("seed", "--demo", verbosity=0, stdout=devnull)
        self.assertEqual(Don.objects.count(), 7)
        self.assertEqual(services.impact()["dons_redistribues"], 2)


class PageSmokeTests(BaseTestCase):
    """Chaque page du menu de chaque rôle s'affiche sans erreur."""

    def test_admin_can_verify_association_and_unlock_request_review(self):
        self.set_pending(self.association)
        request = self.create_request("EN_ATTENTE")
        admin = Utilisateur.objects.create_superuser(
            "admin@example.com", PASSWORD, nom="Admin",
        )
        self.client.force_login(admin)

        response = self.client.get(reverse("admin_associations"))
        self.assertContains(response, "Vérifier")
        profile = self.association.profil_association
        response = self.client.post(
            reverse("admin_verifier_association", args=[profile.pk]),
            {"statut": "VERIFIEE"},
        )
        self.assertRedirects(response, reverse("admin_associations"))

        profile.refresh_from_db()
        self.assertEqual(profile.statut_verification, "VERIFIEE")
        self.assertEqual(profile.verifiee_par, admin)
        self.assertTrue(Notification.objects.filter(
            destinataire=self.association,
            titre="Association vérifiée",
        ).exists())

        self.client.force_login(self.association)
        self.assertContains(self.client.get(reverse("asso_demandes")), request.titre)

    def test_association_dashboard_shows_requests_only_after_verification(self):
        request = self.create_request("EN_ATTENTE")
        self.client.force_login(self.association)

        response = self.client.get(reverse("dashboard"))
        self.assertContains(response, request.titre)
        self.assertEqual(
            self.client.get(reverse("demande_detail", args=[request.pk])).status_code,
            200,
        )

        self.set_pending(self.association)
        response = self.client.get(reverse("dashboard"))
        self.assertContains(response, "doit être vérifiée")
        self.assertNotContains(response, request.titre)

    def test_association_can_open_notification_and_linked_request_details(self):
        request = self.create_request("EN_ATTENTE")
        notification = Notification.objects.create(
            destinataire=self.association,
            titre="Nouvelle demande à examiner",
            message="Une nouvelle demande est disponible.",
            lien=reverse("demande_detail", args=[request.pk]),
        )
        self.client.force_login(self.association)

        response = self.client.get(reverse("dashboard"))
        self.assertContains(response, reverse("notification_open", args=[notification.pk]))
        self.assertContains(response, 'target="_blank"')
        open_response = self.client.get(reverse("notification_open", args=[notification.pk]))
        self.assertEqual(open_response.status_code, 302)
        self.assertEqual(open_response["Location"], reverse("demande_detail", args=[request.pk]))
        notification.refresh_from_db()
        self.assertTrue(notification.lue)
        detail_response = self.client.get(reverse("notification_detail", args=[notification.pk]))
        self.assertContains(detail_response, "Voir les détails")
        self.assertContains(detail_response, reverse("demande_detail", args=[request.pk]))
        self.assertEqual(
            self.client.get(reverse("demande_detail", args=[request.pk])).status_code,
            200,
        )

    def test_notifications_are_rendered_and_can_be_marked_read(self):
        Notification.objects.create(
            destinataire=self.beneficiary,
            titre="Demande validée",
            message="Votre demande a été validée.",
            lien=reverse("mes_demandes"),
        )
        Notification.objects.create(
            destinataire=self.donor,
            titre="Autre utilisateur",
            message="Cette notification ne doit pas apparaître.",
        )

        self.client.force_login(self.beneficiary)
        response = self.client.get(reverse("dashboard"))

        self.assertContains(response, "Demande validée")
        self.assertContains(response, "Votre demande a été validée.")
        self.assertNotContains(response, "Cette notification ne doit pas apparaître.")

        notification = Notification.objects.get(destinataire=self.beneficiary)
        response = self.client.post(reverse("notification_mark_read", args=[notification.pk]))
        self.assertEqual(response.status_code, 200)
        notification.refresh_from_db()
        self.assertTrue(notification.lue)

        response = self.client.get(reverse("notification_detail", args=[notification.pk]))
        self.assertContains(response, "Demande validée")
        self.assertContains(response, "Voir les détails")

        response = self.client.post(reverse("notifications_mark_all_read"))
        self.assertEqual(response.status_code, 200)

    def test_every_menu_page_renders_for_every_role(self):
        from .context_processors import ADMIN_EXTRA, MENUS

        call_command("seed", "--demo", verbosity=0, stdout=open("nul" if __import__("os").name == "nt" else "/dev/null", "w"))
        admin = Utilisateur.objects.create_superuser("admin@example.com", PASSWORD, nom="Admin")
        users = {
            "donateur": Utilisateur.objects.get(email="donateur@demo.tn"),
            "association": Utilisateur.objects.get(email="association@demo.tn"),
            "beneficiaire": Utilisateur.objects.get(email="beneficiaire@demo.tn"),
            "logistique": Utilisateur.objects.get(email="livreur@demo.tn"),
            "admin": admin,
        }
        for role, user in users.items():
            self.client.force_login(user)
            pages = MENUS[role] + (ADMIN_EXTRA if role == "admin" else [])
            for _label, name in pages:
                with self.subTest(role=role, page=name):
                    self.assertEqual(self.client.get(reverse(name)).status_code, 200)
        don = Don.objects.first()
        demande = DemandeAide.objects.first()
        self.client.force_login(users["association"])
        self.assertEqual(self.client.get(reverse("don_detail", args=[don.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("demande_detail", args=[demande.pk])).status_code, 200)


class ApiAccountTests(BaseTestCase):
    """BF1 côté API mobile : inscription, profil de rôle, mot de passe."""

    def setUp(self):
        super().setUp()
        self.api = APIClient()

    def auth(self, user=None, password=PASSWORD):
        user = user or self.donor
        tokens = self.api.post(reverse("api:login"), {"email": user.email, "password": password}, format="json").data
        self.api.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
        return tokens

    def test_register_returns_tokens_and_role_profile(self):
        response = self.api.post(reverse("api:register"), {
            "nom": "Resto", "email": "Resto@Example.com", "password": "Strong-Pass-2026",
            "role": "donateur", "profil": {"type_donateur": "restaurant"},
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertIn("access", response.data)
        self.assertEqual(response.data["user"]["email"], "resto@example.com")
        self.assertEqual(response.data["user"]["profil"]["type_donateur"], "restaurant")

    def test_register_refuses_admin_duplicate_and_weak_password(self):
        base = {"nom": "X", "email": "x@example.com", "password": "Strong-Pass-2026", "role": "donateur"}
        url = reverse("api:register")
        self.assertEqual(self.api.post(url, {**base, "role": "admin"}, format="json").status_code, 400)
        self.assertEqual(self.api.post(url, {**base, "email": self.donor.email}, format="json").status_code, 400)
        response = self.api.post(url, {**base, "password": "12345678"}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("password", response.data)

    def test_register_refuses_protected_profile_fields(self):
        response = self.api.post(reverse("api:register"), {
            "nom": "Asso", "email": "asso2@example.com", "password": "Strong-Pass-2026",
            "role": "association", "profil": {"statut_verification": "VERIFIEE"},
        }, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(Utilisateur.objects.filter(email="asso2@example.com").exists())

    def test_me_exposes_and_updates_role_profile(self):
        self.set_pending(self.association)
        self.auth(self.association)
        response = self.api.get(reverse("api:me"))
        self.assertEqual(response.data["profil"]["statut_verification"], "EN_ATTENTE")
        response = self.api.patch(reverse("api:me"), {"profil": {"description": "Aide alimentaire"}}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["profil"]["description"], "Aide alimentaire")

    def test_me_cannot_self_verify_association_or_take_email(self):
        self.set_pending(self.association)
        self.auth(self.association)
        response = self.api.patch(reverse("api:me"), {"profil": {"statut_verification": "VERIFIEE"}}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(ProfilAssociation.objects.get(utilisateur=self.association).statut_verification, "EN_ATTENTE")
        response = self.api.patch(reverse("api:me"), {"email": self.donor.email}, format="json")
        self.assertEqual(response.status_code, 400)

    def test_password_change_revokes_old_refresh_tokens(self):
        old = self.auth()
        response = self.api.post(reverse("api:password_change"), {
            "old_password": PASSWORD, "new_password": "Brand-New-2026",
        }, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        refresh = reverse("api:token_refresh")
        self.assertEqual(self.api.post(refresh, {"refresh": old["refresh"]}, format="json").status_code, 401)
        self.assertEqual(self.api.post(refresh, {"refresh": response.data["refresh"]}, format="json").status_code, 200)

    def test_password_change_wrong_old_password(self):
        self.auth()
        response = self.api.post(reverse("api:password_change"), {
            "old_password": "wrong", "new_password": "Brand-New-2026",
        }, format="json")
        self.assertEqual(response.status_code, 400)

    def test_password_reset_request_and_confirm(self):
        reset = reverse("api:password_reset")
        self.assertEqual(self.api.post(reset, {"email": "nobody@example.com"}, format="json").status_code, 200)
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(self.api.post(reset, {"email": self.donor.email}, format="json").status_code, 200)
        self.assertEqual(len(mail.outbox), 1)

        uid, token = reset_link_args(self.donor)
        url = reverse("api:password_reset_confirm")
        self.assertEqual(self.api.post(url, {"uid": uid, "token": token, "new_password": "123"}, format="json").status_code, 400)
        self.assertEqual(self.api.post(url, {"uid": uid, "token": token, "new_password": "Reset-Pass-2026"}, format="json").status_code, 200)
        self.assertEqual(self.api.post(url, {"uid": uid, "token": token, "new_password": "Again-Pass-2026"}, format="json").status_code, 400)
        self.donor.refresh_from_db()
        self.assertTrue(self.donor.check_password("Reset-Pass-2026"))


class RateLimitTests(BaseTestCase):
    def test_web_login_blocked_after_too_many_failures(self):
        for _ in range(10):
            self.client.post(reverse("login"), {"email": self.donor.email, "mot_de_passe": "wrong"})
        response = self.client.post(reverse("login"), {"email": self.donor.email, "mot_de_passe": PASSWORD})
        self.assertEqual(response.status_code, 429)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_web_successful_login_resets_counter(self):
        for _ in range(9):
            self.client.post(reverse("login"), {"email": self.donor.email, "mot_de_passe": "wrong"})
        self.client.post(reverse("login"), {"email": self.donor.email, "mot_de_passe": PASSWORD})
        self.client.logout()
        self.client.post(reverse("login"), {"email": self.donor.email, "mot_de_passe": "wrong"})
        response = self.client.post(reverse("login"), {"email": self.donor.email, "mot_de_passe": PASSWORD})
        self.assertRedirects(response, reverse("dashboard"))

    def test_web_password_reset_is_limited(self):
        for _ in range(5):
            self.client.post(reverse("mot_de_passe_oublie"), {"email": self.donor.email})
        response = self.client.post(reverse("mot_de_passe_oublie"), {"email": self.donor.email})
        self.assertEqual(response.status_code, 429)
        self.assertEqual(len(mail.outbox), 5)

    def test_api_login_is_throttled(self):
        api = APIClient()
        url = reverse("api:login")
        for _ in range(10):
            api.post(url, {"email": self.donor.email, "password": "wrong"}, format="json")
        response = api.post(url, {"email": self.donor.email, "password": PASSWORD}, format="json")
        self.assertEqual(response.status_code, 429)

    def test_api_password_reset_is_throttled(self):
        api = APIClient()
        url = reverse("api:password_reset")
        for _ in range(5):
            api.post(url, {"email": self.donor.email}, format="json")
        self.assertEqual(api.post(url, {"email": self.donor.email}, format="json").status_code, 429)


class AssociationAccountTests(BaseTestCase):
    def register_association(self, **extra):
        data = {
            "nom": "Asso Tunis", "email": "asso.tunis@example.com", "telephone": "71000000", "ville": "Tunis",
            "role": "association", "mot_de_passe": "Strong-Pass-2026", "confirmation": "Strong-Pass-2026",
        }
        data.update(extra)
        return self.client.post(reverse("register"), data)

    def test_association_registration_requires_registration_number(self):
        response = self.register_association()
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Utilisateur.objects.filter(email="asso.tunis@example.com").exists())

    def test_association_registration_saves_profile(self):
        response = self.register_association(numero_enregistrement="RNE-12345", description="Aide alimentaire")
        self.assertRedirects(response, reverse("dashboard"))
        profil = ProfilAssociation.objects.get(utilisateur__email="asso.tunis@example.com")
        self.assertEqual(profil.numero_enregistrement, "RNE-12345")
        self.assertEqual(profil.description, "Aide alimentaire")
        self.assertEqual(profil.statut_verification, "EN_ATTENTE")

    def test_donor_registration_ignores_association_fields(self):
        response = self.client.post(reverse("register"), {
            "nom": "Donor2", "email": "donor2@example.com", "telephone": "1", "ville": "Sfax", "role": "donateur",
            "mot_de_passe": "Strong-Pass-2026", "confirmation": "Strong-Pass-2026",
            "numero_enregistrement": "X",
        })
        self.assertRedirects(response, reverse("dashboard"))
        self.assertFalse(ProfilAssociation.objects.filter(utilisateur__email="donor2@example.com").exists())

    def test_association_can_edit_its_profile_on_web(self):
        self.set_pending(self.association)
        self.client.force_login(self.association)
        response = self.client.get(reverse("profil"))
        self.assertContains(response, "numero_enregistrement")
        response = self.client.post(reverse("profil"), {
            "nom": "association", "email": self.association.email, "telephone": "", "ville": "Tunis",
            "numero_enregistrement": "RNE-999", "description": "Nouvelle description",
        })
        self.assertRedirects(response, reverse("profil"))
        profil = ProfilAssociation.objects.get(utilisateur=self.association)
        self.assertEqual(profil.numero_enregistrement, "RNE-999")
        self.assertEqual(profil.statut_verification, "EN_ATTENTE")

    def test_logged_in_user_is_redirected_from_registration(self):
        self.client.force_login(self.donor)
        self.assertRedirects(self.client.get(reverse("register")), reverse("dashboard"))

    def test_donor_profile_page_has_no_association_fields(self):
        self.client.force_login(self.donor)
        self.assertNotContains(self.client.get(reverse("profil")), "numero_enregistrement")


# BF2 — dons : photos, modification, expiration, API mobile

import shutil
import tempfile
from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from PIL import Image

_MEDIA_TEST = tempfile.mkdtemp(prefix="rahma-media-test-")


def image_upload(name="photo.jpg", fmt="JPEG", size=(2400, 1200), exif_gps=False):
    buf = BytesIO()
    img = Image.new("RGB", size, (200, 80, 40))
    kwargs = {}
    if exif_gps:
        exif = Image.Exif()
        exif[0x010F] = "PhoneMaker"          # Make
        exif[0x8825] = {1: "N", 2: (36.0, 48.0, 0.0)}  # GPSInfo
        kwargs["exif"] = exif
    img.save(buf, format=fmt, **kwargs)
    content_type = {"JPEG": "image/jpeg", "PNG": "image/png", "GIF": "image/gif"}[fmt]
    return SimpleUploadedFile(name, buf.getvalue(), content_type=content_type)


@override_settings(MEDIA_ROOT=_MEDIA_TEST)
class DonationBF2Tests(BaseTestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(_MEDIA_TEST, ignore_errors=True)

    def donation_payload(self, **extra):
        data = {
            "categorie": self.category.pk, "titre": "Couvertures", "description": "Lot de couvertures",
            "quantite": 4, "etat": "Bon", "localisation": "Tunis",
        }
        data.update(extra)
        return data

    # --- photos -----------------------------------------------------------
    def test_web_publish_with_photo_is_resized_and_stripped(self):
        self.client.force_login(self.donor)
        response = self.client.post(reverse("don_nouveau"), self.donation_payload(photo=image_upload(exif_gps=True)))
        self.assertRedirects(response, reverse("mes_dons"))
        don = Don.objects.get(titre="Couvertures")
        self.assertTrue(don.photo.name.startswith("dons/"))
        self.assertTrue(don.photo.name.endswith(".jpg"))
        with Image.open(don.photo.path) as img:
            self.assertEqual(img.format, "JPEG")
            self.assertLessEqual(max(img.size), 1600)
            self.assertEqual(len(img.getexif()), 0)

    def test_png_with_transparency_is_converted(self):
        buf = BytesIO()
        Image.new("RGBA", (50, 50), (0, 0, 0, 0)).save(buf, format="PNG")
        upload = SimpleUploadedFile("t.png", buf.getvalue(), content_type="image/png")
        don = services.publier_don(self.donor, titre="T", categorie=self.category, description="d",
                                   quantite=1, etat="Bon", localisation="Tunis", photo=upload)
        with Image.open(don.photo.path) as img:
            self.assertEqual(img.mode, "RGB")

    def test_non_image_and_unsupported_format_are_refused(self):
        fake = SimpleUploadedFile("x.jpg", b"not an image", content_type="image/jpeg")
        with self.assertRaises(services.ActionRefusee):
            services.preparer_photo(fake)
        with self.assertRaises(services.ActionRefusee):
            services.preparer_photo(image_upload("x.gif", fmt="GIF", size=(10, 10)))

    @override_settings(DON_PHOTO_MAX_OCTETS=1000)
    def test_too_large_photo_is_refused(self):
        with self.assertRaises(services.ActionRefusee):
            services.preparer_photo(image_upload(size=(800, 800)))

    # --- modification -----------------------------------------------------
    def test_donor_can_edit_available_donation_and_replace_photo(self):
        don = services.publier_don(self.donor, titre="Old", categorie=self.category, description="d",
                                   quantite=1, etat="Bon", localisation="Tunis", photo=image_upload())
        old_path = don.photo.path
        self.client.force_login(self.donor)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(reverse("don_modifier", args=[don.pk]),
                                        self.donation_payload(titre="New", photo=image_upload()))
        self.assertRedirects(response, reverse("don_detail", args=[don.pk]))
        don.refresh_from_db()
        self.assertEqual(don.titre, "New")
        self.assertNotEqual(don.photo.path, old_path)
        import os
        self.assertFalse(os.path.exists(old_path))

    def test_reserved_donation_cannot_be_edited(self):
        don = self.create_donation("RESERVE")
        with self.assertRaises(services.ActionRefusee):
            services.modifier_don(don.pk, self.donor, titre="X")
        self.client.force_login(self.donor)
        response = self.client.get(reverse("don_modifier", args=[don.pk]))
        self.assertRedirects(response, reverse("don_detail", args=[don.pk]))

    def test_other_donor_cannot_edit_or_view(self):
        don = self.create_donation()
        other = self.create_user("donateur", "other@example.com")
        with self.assertRaises(services.PermissionRefusee):
            services.modifier_don(don.pk, other, titre="X")
        self.client.force_login(other)
        self.assertEqual(self.client.get(reverse("don_detail", args=[don.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("don_modifier", args=[don.pk])).status_code, 404)

    def test_association_and_logistics_can_view_any_donation(self):
        don = self.create_donation()
        for user in (self.association, self.logistician):
            self.client.force_login(user)
            self.assertEqual(self.client.get(reverse("don_detail", args=[don.pk])).status_code, 200)

    # --- expiration et vérification -------------------------------------
    def test_expired_donations_are_hidden_and_cannot_be_reserved(self):
        expired = self.create_donation()
        Don.objects.filter(pk=expired.pk).update(date_limite=timezone.localdate() - timedelta(days=1))
        fresh = self.create_donation()
        self.assertEqual(list(services.dons_disponibles()), [fresh])
        with self.assertRaises(services.ActionRefusee):
            services.reserver_don(expired.pk, self.association)
        self.client.force_login(self.association)
        self.assertNotContains(self.client.get(reverse("dons_liste")), reverse("don_detail", args=[expired.pk]))

    def test_unverified_association_cannot_reserve(self):
        self.set_pending(self.association)
        don = self.create_donation()
        with self.assertRaises(services.PermissionRefusee):
            services.reserver_don(don.pk, self.association)
        don.refresh_from_db()
        self.assertEqual(don.statut, "DISPONIBLE")

    def test_publish_refuses_past_deadline(self):
        with self.assertRaises(services.ActionRefusee):
            services.publier_don(self.donor, titre="T", categorie=self.category, description="d", quantite=1,
                                 etat="Bon", localisation="Tunis",
                                 date_limite=timezone.localdate() - timedelta(days=1))


@override_settings(MEDIA_ROOT=_MEDIA_TEST)
class ApiDonationTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.api = APIClient()

    def as_user(self, user):
        self.api.force_authenticate(user)

    def test_donor_publishes_with_photo_via_multipart(self):
        self.as_user(self.donor)
        response = self.api.post(reverse("api:dons"), {
            "titre": "Livres", "categorie": self.category.pk, "description": "Livres scolaires",
            "quantite": 10, "etat": "Bon", "localisation": "Sousse", "photo": image_upload(),
        }, format="multipart")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertTrue(response.data["ref"].startswith("RAHMA-DON-"))
        self.assertTrue(response.data["photo"].startswith("http://testserver/media/dons/"))

    def test_only_donors_can_publish(self):
        self.as_user(self.association)
        response = self.api.post(reverse("api:dons"), {
            "titre": "X", "categorie": self.category.pk, "description": "d",
            "quantite": 1, "etat": "Bon", "localisation": "Tunis",
        }, format="json")
        self.assertEqual(response.status_code, 403)

    def test_publish_validation_errors(self):
        self.as_user(self.donor)
        response = self.api.post(reverse("api:dons"), {"titre": "X", "quantite": 0}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("quantite", response.data)
        self.assertIn("categorie", response.data)

    def test_list_available_filters_and_permissions(self):
        a = self.create_donation()
        Don.objects.filter(pk=a.pk).update(titre="Riz")
        self.create_donation()
        self.create_donation("RESERVE")
        self.as_user(self.association)
        response = self.api.get(reverse("api:dons"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 2)
        response = self.api.get(reverse("api:dons"), {"q": "riz", "tri": "distance"})
        self.assertEqual([d["id"] for d in response.data["results"]], [a.pk])
        self.as_user(self.donor)
        self.assertEqual(self.api.get(reverse("api:dons")).status_code, 403)

    def test_detail_includes_history_and_hides_other_donors(self):
        don = services.publier_don(self.donor, titre="T", categorie=self.category, description="d",
                                   quantite=1, etat="Bon", localisation="Tunis")
        self.as_user(self.donor)
        response = self.api.get(reverse("api:don_detail", args=[don.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["historique"][0]["nouveau_statut"], "DISPONIBLE")
        self.as_user(self.create_user("donateur", "other@example.com"))
        self.assertEqual(self.api.get(reverse("api:don_detail", args=[don.pk])).status_code, 404)

    def test_patch_edits_and_removes_photo(self):
        don = services.publier_don(self.donor, titre="T", categorie=self.category, description="d",
                                   quantite=1, etat="Bon", localisation="Tunis", photo=image_upload())
        self.as_user(self.donor)
        response = self.api.patch(reverse("api:don_detail", args=[don.pk]),
                                  {"quantite": 5, "supprimer_photo": True}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["quantite"], 5)
        self.assertIsNone(response.data["photo"])

    def test_patch_refused_once_reserved(self):
        don = self.create_donation("RESERVE")
        self.as_user(self.donor)
        response = self.api.patch(reverse("api:don_detail", args=[don.pk]), {"quantite": 5}, format="json")
        self.assertEqual(response.status_code, 400)

    def test_status_flow_through_api(self):
        don = self.create_donation()
        self.as_user(self.association)
        r = self.api.post(reverse("api:don_statut", args=[don.pk]), {"statut": "RESERVE"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["statut"], "RESERVE")
        # le donateur ne peut pas sauter d'étape (RECU est une action d'association)
        self.as_user(self.donor)
        r = self.api.post(reverse("api:don_statut", args=[don.pk]), {"statut": "RECU"}, format="json")
        self.assertIn(r.status_code, (400, 403))
        r = self.api.post(reverse("api:don_statut", args=[don.pk]), {"statut": "COLLECTE"}, format="json")
        self.assertEqual(r.data["statut"], "COLLECTE")

    def test_unverified_association_gets_403_on_reserve(self):
        self.set_pending(self.association)
        don = self.create_donation()
        self.as_user(self.association)
        r = self.api.post(reverse("api:don_statut", args=[don.pk]), {"statut": "RESERVE"}, format="json")
        self.assertEqual(r.status_code, 403)

    def test_mes_dons_lists_only_own_donations(self):
        mine = self.create_donation()
        self.create_donation(donor=self.create_user("donateur", "other@example.com"))
        self.as_user(self.donor)
        response = self.api.get(reverse("api:mes_dons"))
        self.assertEqual([d["id"] for d in response.data["results"]], [mine.pk])
        self.assertEqual(self.api.get(reverse("api:mes_dons"), {"statut": "ANNULE"}).data["count"], 0)


# BF3 — demandes d'aide : suivi complet, refus motivé, confidentialité, API

class HelpRequestBF3Tests(BaseTestCase):
    def validated_request(self, **extra):
        req = self.create_request("VALIDE")
        DemandeAide.objects.filter(pk=req.pk).update(association=self.association, **extra)
        req.refresh_from_db()
        return req

    def reserve_and_accept(self, req, don=None):
        don = don or self.create_donation()
        reservation = services.reserver_don(don.pk, self.association, demande=req)
        services.repondre_reservation(reservation.pk, "CONFIRMEE", self.donor)
        return don, reservation

    def statut(self, req):
        req.refresh_from_db()
        return req.statut

    def test_new_request_notifies_verified_association_and_refreshes_pending_list(self):
        self.create_donation()
        self.client.force_login(self.beneficiary)
        response = self.client.post(reverse("demande_nouvelle"), {
            "categorie": self.category.pk,
            "titre": "Aide alimentaire urgente",
            "description": "Produits alimentaires pour la famille",
            "quantite": 2,
            "motif": "Besoin urgent",
            "priorite": "ELEVEE",
            "localisation": "Tunis",
        })
        self.assertEqual(response.status_code, 302)

        request = DemandeAide.objects.get(titre="Aide alimentaire urgente")
        notification = Notification.objects.get(
            destinataire=self.association,
            titre="Nouvelle demande à examiner",
        )
        self.assertEqual(notification.lien, reverse("demande_detail", args=[request.pk]))
        self.assertIn("Colis alimentaire", notification.message)

        self.client.force_login(self.association)
        response = self.client.get(reverse("asso_demandes"))
        self.assertContains(response, request.titre)
        status_response = self.client.get(reverse("notifications_status"))
        self.assertEqual(status_response.json()["pending_requests"], 1)
        self.assertEqual(status_response.json()["latest_id"], notification.pk)

    def test_unverified_association_is_told_why_it_cannot_review_requests(self):
        self.set_pending(self.association)
        self.client.force_login(self.association)
        response = self.client.get(reverse("asso_demandes"))
        self.assertContains(response, "doit être vérifiée")
        self.assertContains(response, "Aucune demande en attente.")
        status_response = self.client.get(reverse("notifications_status"))
        self.assertEqual(status_response.json()["pending_requests"], 0)

    # --- parcours complet ---------------------------------------------------
    def test_full_journey_with_delivery_mission(self):
        self.client.force_login(self.beneficiary)
        self.client.post(reverse("demande_nouvelle"), {
            "categorie": self.category.pk, "titre": "Colis", "description": "Pour 4 personnes",
            "quantite": 1, "motif": "Perte d'emploi", "priorite": "ELEVEE", "localisation": "Tunis",
        })
        req = DemandeAide.objects.get(titre="Colis")
        self.assertEqual(req.statut, "EN_ATTENTE")

        self.post_action(self.association, "request", req.pk, "VALIDE")
        self.assertEqual(self.statut(req), "VALIDE")

        don = self.create_donation()
        self.client.force_login(self.association)
        response = self.client.post(reverse("asso_demande_dons", args=[req.pk]), {"don": don.pk})
        self.assertRedirects(response, reverse("demande_detail", args=[req.pk]))
        self.assertEqual(self.statut(req), "VALIDE")  # en attente de la réponse du donateur

        reservation = Reservation.objects.get(don=don)
        self.assertEqual(reservation.demande_id, req.pk)
        services.repondre_reservation(reservation.pk, "CONFIRMEE", self.donor)
        self.assertEqual(self.statut(req), "DON_TROUVE")

        mission = services.creer_mission(don.pk, self.association)
        for code in ("ACCEPTE", "EN_ROUTE", "RECUPERE"):
            services.avancer_mission(mission.pk, code, self.logistician)
        self.assertEqual(self.statut(req), "DON_TROUVE")
        services.avancer_mission(mission.pk, "EN_LIVRAISON", self.logistician)
        self.assertEqual(self.statut(req), "EN_LIVRAISON")

        self.post_action(self.beneficiary, "request", req.pk, "RECU")
        self.assertEqual(self.statut(req), "RECU")
        steps = list(services.historique(req).values_list("nouveau_statut", flat=True))
        for code in ("EN_ATTENTE", "VALIDE", "DON_TROUVE", "EN_LIVRAISON", "RECU"):
            self.assertIn(code, steps)
        titles = set(Notification.objects.filter(destinataire=self.beneficiary).values_list("titre", flat=True))
        self.assertTrue({"Demande validée", "Un don a été trouvé", "Livraison en cours"} <= titles)

    def test_direct_handover_moves_request_to_delivery(self):
        req = self.validated_request()
        don, _ = self.reserve_and_accept(req)
        services.changer_statut_don(don.pk, "COLLECTE", self.donor)
        services.changer_statut_don(don.pk, "RECU", self.association)
        self.assertEqual(self.statut(req), "DON_TROUVE")
        services.changer_statut_don(don.pk, "DISTRIBUE", self.association)
        self.assertEqual(self.statut(req), "EN_LIVRAISON")

    def test_donor_refusal_keeps_request_validated_and_allows_another_donation(self):
        req = self.validated_request()
        don = self.create_donation()
        reservation = services.reserver_don(don.pk, self.association, demande=req)
        with self.assertRaises(services.ActionRefusee):  # une seule réservation active par demande
            services.reserver_don(self.create_donation().pk, self.association, demande=req)
        services.repondre_reservation(reservation.pk, "REFUSEE", self.donor)
        self.assertEqual(self.statut(req), "VALIDE")
        self.reserve_and_accept(req)
        self.assertEqual(self.statut(req), "DON_TROUVE")

    def test_cannot_reserve_for_other_association_or_unvalidated_request(self):
        other = self.create_user("association", "asso2@example.com")
        ProfilAssociation.objects.filter(utilisateur=other).update(statut_verification="VERIFIEE")
        req = self.validated_request()
        with self.assertRaises(services.PermissionRefusee):
            services.reserver_don(self.create_donation().pk, other, demande=req)
        pending = self.create_request("EN_ATTENTE")
        with self.assertRaises(services.ActionRefusee):
            services.reserver_don(self.create_donation().pk, self.association, demande=pending)
        self.assertFalse(Reservation.objects.exists())

    def test_receipt_only_once_delivery_started(self):
        req = self.validated_request()
        with self.assertRaises(services.ActionRefusee):
            services.confirmer_reception_demande(req.pk, self.beneficiary)

    # --- refus motivé -------------------------------------------------------
    def test_refusal_requires_reason_and_shows_it(self):
        req = self.create_request("EN_ATTENTE")
        self.post_action(self.association, "request", req.pk, "REFUSE")
        self.assertEqual(self.statut(req), "EN_ATTENTE")
        self.post_action(self.association, "request", req.pk, "REFUSE", motif_refus="Hors de notre zone")
        self.assertEqual(self.statut(req), "REFUSE")
        self.client.force_login(self.beneficiary)
        self.assertContains(self.client.get(reverse("demande_detail", args=[req.pk])), "Hors de notre zone")

    def test_unverified_association_cannot_review(self):
        self.set_pending(self.association)
        req = self.create_request("EN_ATTENTE")
        with self.assertRaises(services.PermissionRefusee):
            services.traiter_demande(req.pk, "VALIDE", self.association)
        self.client.force_login(self.association)
        self.assertContains(self.client.get(reverse("asso_demandes")), "doit être vérifiée")
        self.assertEqual(self.client.get(reverse("demande_detail", args=[req.pk])).status_code, 404)

    # --- confidentialité ----------------------------------------------------
    def test_beneficiary_cannot_see_other_requests(self):
        req = self.create_request("EN_ATTENTE")
        other = self.create_user("beneficiaire", "other.benef@example.com")
        self.client.force_login(other)
        self.assertEqual(self.client.get(reverse("demande_detail", args=[req.pk])).status_code, 404)

    def test_association_sees_pending_and_own_but_not_others(self):
        pending = self.create_request("EN_ATTENTE")
        mine = self.validated_request()
        other = self.create_user("association", "asso2@example.com")
        theirs = self.create_request("VALIDE")
        DemandeAide.objects.filter(pk=theirs.pk).update(association=other)
        visible = set(services.demandes_visibles(self.association).values_list("pk", flat=True))
        self.assertEqual(visible, {pending.pk, mine.pk})
        self.client.force_login(self.association)
        page = self.client.get(reverse("asso_demandes"))
        self.assertNotContains(page, reverse("demande_detail", args=[theirs.pk]))

    def test_pending_requests_sorted_by_urgency(self):
        low = self.create_request("EN_ATTENTE")
        urgent = self.create_request("EN_ATTENTE")
        DemandeAide.objects.filter(pk=low.pk).update(priorite="FAIBLE")
        DemandeAide.objects.filter(pk=urgent.pk).update(priorite="URGENTE")
        self.assertEqual(list(services.demandes_en_attente().values_list("pk", flat=True))[:2], [urgent.pk, low.pk])

    # --- modification / annulation ------------------------------------------
    def test_beneficiary_can_edit_and_cancel_pending_request(self):
        req = self.create_request("EN_ATTENTE")
        self.client.force_login(self.beneficiary)
        response = self.client.post(reverse("demande_modifier", args=[req.pk]), {
            "categorie": self.category.pk, "titre": "Nouveau titre", "description": "d",
            "quantite": 3, "motif": "m", "priorite": "URGENTE", "localisation": "Sfax",
        })
        self.assertRedirects(response, reverse("demande_detail", args=[req.pk]))
        req.refresh_from_db()
        self.assertEqual((req.titre, req.priorite), ("Nouveau titre", "URGENTE"))
        self.post_action(self.beneficiary, "request", req.pk, "ANNULEE")
        self.assertEqual(self.statut(req), "ANNULEE")

    def test_validated_request_cannot_be_edited_or_cancelled(self):
        req = self.validated_request()
        with self.assertRaises(services.ActionRefusee):
            services.modifier_demande(req.pk, self.beneficiary, titre="X")
        with self.assertRaises(services.ActionRefusee):
            services.annuler_demande(req.pk, self.beneficiary)

    def test_my_requests_status_filter(self):
        self.create_request("EN_ATTENTE")
        refused = self.create_request("REFUSE")
        self.client.force_login(self.beneficiary)
        response = self.client.get(reverse("mes_demandes"), {"statut": "REFUSE"})
        self.assertEqual([r.pk for r in response.context["requests"]], [refused.pk])

    def test_find_donation_page_lists_same_category_nearest_first(self):
        req = self.validated_request(latitude=36.80, longitude=10.18)
        other_cat = Categorie.objects.create(nom="Vêtements")
        far = self.create_donation()
        near = self.create_donation()
        wrong = self.create_donation()
        Don.objects.filter(pk=far.pk).update(latitude=34.74, longitude=10.76)
        Don.objects.filter(pk=near.pk).update(latitude=36.81, longitude=10.17)
        Don.objects.filter(pk=wrong.pk).update(categorie=other_cat)
        self.client.force_login(self.association)
        response = self.client.get(reverse("asso_demande_dons", args=[req.pk]))
        self.assertEqual([d.pk for d in response.context["donations"]][:2], [near.pk, far.pk])
        self.assertNotIn(wrong.pk, [d.pk for d in response.context["donations"]])


class ApiHelpRequestTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.api = APIClient()

    def as_user(self, user):
        self.api.force_authenticate(user)

    def payload(self, **extra):
        data = {"titre": "Couches", "categorie": self.category.pk, "description": "Pour bébé",
                "quantite": 2, "motif": "Naissance", "priorite": "URGENTE", "localisation": "Tunis"}
        data.update(extra)
        return data

    def test_beneficiary_submits_lists_edits_and_cancels(self):
        self.as_user(self.beneficiary)
        r = self.api.post(reverse("api:demandes"), self.payload(), format="json")
        self.assertEqual(r.status_code, 201, r.data)
        pk = r.data["id"]
        self.assertEqual(r.data["statut"], "EN_ATTENTE")
        self.assertEqual(self.api.get(reverse("api:demandes")).data["count"], 1)
        r = self.api.patch(reverse("api:demande_detail", args=[pk]), {"quantite": 5}, format="json")
        self.assertEqual(r.data["quantite"], 5)
        self.assertEqual(r.data["priorite"], "URGENTE")  # PATCH partiel : le reste ne change pas
        r = self.api.post(reverse("api:demande_statut", args=[pk]), {"statut": "ANNULEE"}, format="json")
        self.assertEqual(r.data["statut"], "ANNULEE")

    def test_only_beneficiaries_can_submit(self):
        self.as_user(self.donor)
        self.assertEqual(self.api.post(reverse("api:demandes"), self.payload(), format="json").status_code, 403)

    def test_association_reviews_with_reason(self):
        req = self.create_request("EN_ATTENTE")
        self.as_user(self.association)
        listing = self.api.get(reverse("api:demandes"), {"statut": "EN_ATTENTE"})
        self.assertEqual([d["id"] for d in listing.data["results"]], [req.pk])
        url = reverse("api:demande_statut", args=[req.pk])
        self.assertEqual(self.api.post(url, {"statut": "REFUSE"}, format="json").status_code, 400)
        r = self.api.post(url, {"statut": "REFUSE", "motif_refus": "Doublon"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["motif_refus"], "Doublon")
        self.assertEqual(r.data["association"]["id"], self.association.pk)

    def test_association_finds_and_reserves_donation(self):
        req = self.create_request("EN_ATTENTE")
        self.as_user(self.association)
        self.api.post(reverse("api:demande_statut", args=[req.pk]), {"statut": "VALIDE"}, format="json")
        don = self.create_donation()
        r = self.api.get(reverse("api:demande_dons_compatibles", args=[req.pk]))
        self.assertEqual([d["id"] for d in r.data], [don.pk])
        r = self.api.post(reverse("api:demande_reserver", args=[req.pk]), {"don": don.pk}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        r = self.api.post(reverse("api:demande_reserver", args=[req.pk]), {"don": 999999}, format="json")
        self.assertIn(r.status_code, (400, 404))
        detail = self.api.get(reverse("api:demande_detail", args=[req.pk])).data
        self.assertEqual(detail["don"]["id"], don.pk)
        self.assertEqual(detail["historique"][-1]["nouveau_statut"], "VALIDE")

    def test_beneficiary_confirms_receipt_via_api(self):
        req = self.create_request("EN_LIVRAISON")
        self.as_user(self.beneficiary)
        r = self.api.post(reverse("api:demande_statut", args=[req.pk]), {"statut": "RECU"}, format="json")
        self.assertEqual(r.data["statut"], "RECU")

    def test_privacy_through_api(self):
        req = self.create_request("EN_ATTENTE")
        self.as_user(self.create_user("beneficiaire", "other.benef@example.com"))
        self.assertEqual(self.api.get(reverse("api:demande_detail", args=[req.pk])).status_code, 404)
        self.assertEqual(self.api.get(reverse("api:demandes")).data["count"], 0)
        self.set_pending(self.association)
        self.as_user(self.association)
        self.assertEqual(self.api.get(reverse("api:demandes"), {"statut": "EN_ATTENTE"}).data["count"], 0)


class BeneficiariesTests(BaseTestCase):
    """« Mes bénéficiaires » : qui une association peut voir, et quoi."""

    def setUp(self):
        super().setUp()
        Utilisateur.objects.filter(pk=self.beneficiary.pk).update(nom="Amel", ville="Sousse", telephone="+216 20 111 222")
        self.other = self.create_user("association", "other@example.com")
        ProfilAssociation.objects.filter(utilisateur=self.other).update(statut_verification="VERIFIEE")
        self.url = reverse("asso_beneficiaires")
        self.detail = reverse("asso_beneficiaire_detail", args=[self.beneficiary.pk])

    def request_for(self, status, association, title="Demande"):
        demande = self.create_request(status)
        DemandeAide.objects.filter(pk=demande.pk).update(association=association, titre=title)
        return demande

    def test_counts_only_requests_accepted_by_this_association(self):
        for status in ("RECU", "RECU", "VALIDE", "REFUSE"):
            self.request_for(status, self.association)
        self.request_for("RECU", self.other)
        self.create_request("EN_ATTENTE")
        personne = services.beneficiaires_suivis(self.association).get()
        self.assertEqual((personne.nb_demandes, personne.nb_en_cours, personne.nb_recues), (3, 1, 2))

    def test_person_is_hidden_until_a_request_is_accepted(self):
        self.create_request("EN_ATTENTE")
        self.request_for("REFUSE", self.association)
        self.client.force_login(self.association)
        self.assertNotContains(self.client.get(self.url), "Amel")
        self.assertEqual(self.client.get(self.detail).status_code, 404)

    def test_detail_hides_requests_of_another_association(self):
        self.request_for("RECU", self.association, "Colis de mars")
        self.request_for("REFUSE", self.association, "Demande refusée ici")
        self.request_for("VALIDE", self.other, "Suivie ailleurs")
        self.client.force_login(self.association)
        page = self.client.get(self.detail)
        for texte in ("+216 20 111 222", "Sousse", "Colis de mars", "Demande refusée ici"):
            self.assertContains(page, texte)
        self.assertNotContains(page, "Suivie ailleurs")
        admin = Utilisateur.objects.create_superuser("admin@example.com", PASSWORD, nom="Admin")
        self.client.force_login(admin)
        self.assertContains(self.client.get(self.detail), "Suivie ailleurs")

    def test_search(self):
        self.request_for("RECU", self.association)
        self.client.force_login(self.association)
        for q in ("ame", "sousse", "111"):
            self.assertContains(self.client.get(self.url, {"q": q}), self.detail)
        self.assertContains(self.client.get(self.url, {"q": "zzz"}), "Aucun bénéficiaire ne correspond")

    def test_unverified_association_and_other_roles_have_no_access(self):
        self.request_for("RECU", self.association)
        self.set_pending(self.association)
        self.client.force_login(self.association)
        self.assertNotContains(self.client.get(self.url), "Amel")
        self.assertEqual(self.client.get(self.detail).status_code, 404)
        for user in (self.donor, self.beneficiary, self.logistician):
            self.client.force_login(user)
            self.assertNotEqual(self.client.get(self.url).status_code, 200)
            self.assertNotEqual(self.client.get(self.detail).status_code, 200)

    def test_dashboard_number_matches_the_list(self):
        self.request_for("RECU", self.association)
        self.request_for("VALIDE", self.association)
        chiffres = {i["cle"]: i["value"] for i in services.tableau_de_bord(self.association)["indicateurs"]}
        self.assertEqual(chiffres["beneficiaires"], 1)

    def test_api(self):
        self.request_for("RECU", self.association, "Colis de mars")
        self.request_for("VALIDE", self.other, "Suivie ailleurs")
        api = APIClient()
        self.assertEqual(api.get("/api/beneficiaires/").status_code, 401)
        api.force_authenticate(self.donor)
        self.assertEqual(api.get("/api/beneficiaires/").status_code, 403)
        self.assertEqual(api.get(f"/api/beneficiaires/{self.beneficiary.pk}/").status_code, 403)
        api.force_authenticate(self.association)
        data = api.get("/api/beneficiaires/").json()
        ligne = (data["results"] if isinstance(data, dict) else data)[0]
        self.assertEqual((ligne["nom"], ligne["nb_demandes"], ligne["nb_recues"]), ("Amel", 1, 1))
        fiche = api.get(f"/api/beneficiaires/{self.beneficiary.pk}/").json()
        self.assertEqual([d["titre"] for d in fiche["demandes"]], ["Colis de mars"])


class RoleChangeTests(BaseTestCase):
    """L'administrateur change le rôle d'un compte qui n'a pas encore d'activité (BF8)."""

    def setUp(self):
        super().setUp()
        self.admin = Utilisateur.objects.create_superuser("admin@example.com", PASSWORD, nom="Admin")
        self.client.force_login(self.admin)

    def change(self, user, role):
        response = self.client.post(reverse("admin_changer_role", args=[user.pk]), {"role": role}, follow=True)
        user.refresh_from_db()
        return response

    def test_change_replaces_profile_and_notifies_the_user(self):
        mail.outbox.clear()
        response = self.change(self.donor, "beneficiaire")
        self.assertContains(response, "Bénéficiaire »")
        donor = Utilisateur.objects.get(pk=self.donor.pk)
        self.assertEqual(donor.role, "beneficiaire")
        self.assertTrue(ProfilBeneficiaire.objects.filter(utilisateur=donor).exists())
        self.assertFalse(hasattr(donor, "profil_donateur"))
        self.assertTrue(donor.notifications.filter(titre="Votre rôle a changé").exists())
        self.assertEqual([m.to for m in mail.outbox], [[donor.email]])
        self.client.force_login(donor)
        self.assertEqual(self.client.get(reverse("mes_demandes")).status_code, 200)

    def test_new_or_returning_association_must_be_verified(self):
        self.assertTrue(services.association_verifiee(self.association))
        self.change(self.association, "donateur")
        self.change(self.association, "association")
        self.assertEqual(self.association.role, "association")
        self.assertFalse(services.association_verifiee(Utilisateur.objects.get(pk=self.association.pk)))

    def test_refused_when_the_account_has_activity(self):
        don = self.create_donation()
        demande = self.create_request("VALIDE")
        DemandeAide.objects.filter(pk=demande.pk).update(association=self.association)
        Mission.objects.create(don=don, livreur=self.logistician, point_collecte="A", point_livraison="B")
        for user in (self.donor, self.beneficiary, self.association, self.logistician):
            ancien = user.role
            nouveau = "logistique" if ancien != "logistique" else "donateur"
            self.assertContains(self.change(user, nouveau), "a déjà une activité (dons")
            self.assertEqual(user.role, ancien)
        self.assertNotContains(self.client.get(reverse("admin_utilisateurs")), "Changer le rôle")

    def test_every_link_to_an_account_is_checked(self):
        """Un futur modèle lié à un compte doit être ajouté à _ACTIVITE (ou ici s'il est sans rapport avec le rôle)."""
        from .services.admin import _ACTIVITE
        sans_rapport = {(ProfilAssociation, "utilisateur"), (ProfilBeneficiaire, "utilisateur"),
                        (Notification, "destinataire"), (Signalement, "auteur")}
        liens = {
            (rel.related_model, rel.field.name) for rel in Utilisateur._meta.related_objects
            if rel.related_model._meta.app_label == "core" and rel.related_model.__name__ != "ProfilDonateur"
        }
        self.assertEqual(liens - sans_rapport, set(_ACTIVITE))

    def test_admin_role_can_be_neither_given_nor_removed(self):
        self.assertContains(self.change(self.donor, "admin"), "Rôle invalide.")
        self.assertEqual(self.donor.role, "donateur")
        self.assertContains(self.change(self.admin, "donateur"), "administrateur ne peut pas être modifié")
        self.assertEqual(self.admin.role, "admin")
        self.client.force_login(self.association)
        self.change(self.donor, "beneficiaire")
        self.assertEqual(self.donor.role, "donateur")

    def test_api_and_mobile_sessions(self):
        from rest_framework_simplejwt.tokens import RefreshToken
        refresh = str(RefreshToken.for_user(self.donor))
        url = f"/api/admin/utilisateurs/{self.donor.pk}/role/"
        api = APIClient()
        api.force_authenticate(self.donor)
        self.assertEqual(api.post(url, {"role": "association"}).status_code, 403)
        api.force_authenticate(self.admin)
        self.assertEqual(api.post(url, {"role": "admin"}).status_code, 400)
        self.assertEqual(api.post(url, {"role": "association"}).json(), {"id": self.donor.pk, "role": "association"})
        self.assertEqual(APIClient().post("/api/auth/refresh/", {"refresh": refresh}).status_code, 401)


class SupervisionTests(BaseTestCase):
    """L'administrateur suit toutes les livraisons et tous les stocks (BF8)."""

    def setUp(self):
        super().setUp()
        self.admin = Utilisateur.objects.create_superuser("admin@example.com", PASSWORD, nom="Admin")
        self.other = self.create_user("association", "other@example.com")

    def mission(self, title, status="CREE", driver=None, age_hours=0):
        don = self.create_donation(status="RESERVE")
        Don.objects.filter(pk=don.pk).update(titre=title)
        date = timezone.now() - timedelta(hours=age_hours)
        return Mission.objects.create(don=don, association=self.association, livreur=driver, statut=status,
                                      point_collecte="Tunis", point_livraison="Sfax", date_creation=date)

    def titles(self, **params):
        self.client.force_login(self.admin)
        page = self.client.get(reverse("admin_livraisons"), params)
        return {m.don.titre for m in page.context["livraisons"]}

    def test_deliveries_filters_and_search(self):
        self.mission("Libre")
        self.mission("En route", "EN_ROUTE", self.logistician)
        self.mission("Finie", "LIVRE", self.logistician, age_hours=100)
        self.assertEqual(self.titles(), {"Libre", "En route", "Finie"})
        self.assertEqual(self.titles(etat="sans_livreur"), {"Libre"})
        self.assertEqual(self.titles(etat="en_cours"), {"En route"})
        self.assertEqual(self.titles(etat="livrees"), {"Finie"})
        self.assertEqual(self.titles(etat="inconnu"), {"Libre", "En route", "Finie"})
        self.assertEqual(self.titles(q="logistician"), {"En route", "Finie"})

    def test_delivery_without_news_for_48_hours_needs_follow_up(self):
        bloquee = self.mission("Bloquée", "EN_ROUTE", self.logistician, age_hours=72)
        self.mission("Livrée", "LIVRE", self.logistician, age_hours=72)
        self.mission("Récente", age_hours=2)
        self.assertEqual(self.titles(etat="a_relancer"), {"Bloquée"})
        # Un changement de statut récent suffit à ne plus la signaler.
        HistoriqueStatut.objects.create(objet_type="mission", objet_id=bloquee.pk, nouveau_statut="EN_ROUTE")
        self.assertEqual(self.titles(etat="a_relancer"), set())

    def test_delivery_detail_shows_people_and_history_to_admin_only(self):
        mission = self.mission("Colis", "EN_ROUTE", self.logistician)
        HistoriqueStatut.objects.create(objet_type="mission", objet_id=mission.pk, nouveau_statut="EN_ROUTE",
                                        acteur=self.logistician)
        url = reverse("mission_detail", args=[mission.pk])
        self.client.force_login(self.admin)
        page = self.client.get(url)
        for texte in ("Intervenants", self.donor.nom, self.association.nom, self.logistician.nom):
            self.assertContains(page, texte)
        self.client.force_login(self.logistician)
        self.assertNotContains(self.client.get(url), "Intervenants")

    def test_stock_of_every_association_low_first(self):
        Stock.objects.create(association=self.association, nom="Riz", categorie=self.category,
                             quantite_actuelle=20, stock_min=5, stock_max=40)
        Stock.objects.create(association=self.other, nom="Savon", categorie=self.category,
                             quantite_actuelle=1, stock_min=5, stock_max=10)
        self.client.force_login(self.admin)
        url = reverse("admin_stock")

        def noms(**params):
            return [s.nom for s in self.client.get(url, params).context["items"]]

        self.assertEqual(noms(), ["Savon", "Riz"])
        self.assertEqual(noms(etat="faible"), ["Savon"])
        self.assertEqual(noms(association=self.association.pk), ["Riz"])
        self.assertEqual(noms(categorie=999999), [])
        self.assertEqual([s["value"] for s in self.client.get(url).context["stats"]], [2, 1, 1])
        self.assertRedirects(self.client.get(reverse("asso_stock")), url)

    def test_only_admin_has_access(self):
        for user in (self.donor, self.association, self.beneficiary, self.logistician):
            self.client.force_login(user)
            for name in ("admin_livraisons", "admin_stock"):
                self.assertNotEqual(self.client.get(reverse(name)).status_code, 200)
            with self.assertRaises(services.PermissionRefusee):
                services.livraisons_supervisees(user)
            with self.assertRaises(services.PermissionRefusee):
                services.stocks_supervises(user)


class StockQrAndAdminTests(BaseTestCase):
    def test_stock_crud_movements_and_low_stock_priority_escalation(self):
        self.client.force_login(self.association)
        besoin = services.creer_besoin(
            self.association, categorie=self.category, description="Pâtes et riz",
            quantite=20, priorite="MOYENNE", localisation="Tunis",
        )

        # Création d'un article de stock
        response = self.client.post(reverse("asso_stock"), {
            "nom": "Packs alimentaires",
            "categorie": self.category.pk,
            "quantite_actuelle": 10,
            "stock_min": 5,
            "stock_max": 50,
        })
        self.assertRedirects(response, reverse("asso_stock"))
        stock = Stock.objects.get(association=self.association, nom="Packs alimentaires")
        self.assertEqual(MouvementStock.objects.filter(stock=stock, type="ENTREE", quantite=10).count(), 1)

        # Sortie passant sous le seuil -> alerte + hausse priorité du besoin
        response = self.client.post(reverse("asso_stock_mouvement", args=[stock.pk]), {
            "type": "SORTIE",
            "quantite": 7,
        })
        self.assertRedirects(response, reverse("asso_stock"))
        stock.refresh_from_db()
        besoin.refresh_from_db()
        self.assertEqual(stock.quantite_actuelle, 3)
        self.assertTrue(stock.est_faible)
        self.assertEqual(besoin.priorite, "ELEVEE")
        self.assertTrue(Notification.objects.filter(
            destinataire=self.association, titre__startswith="Stock faible",
        ).exists())

        # Sortie supérieure au stock -> refusée
        response = self.client.post(reverse("asso_stock_mouvement", args=[stock.pk]), {
            "type": "SORTIE",
            "quantite": 10,
        })
        self.assertRedirects(response, reverse("asso_stock"))
        stock.refresh_from_db()
        self.assertEqual(stock.quantite_actuelle, 3)

        # Mise à jour des seuils
        self.client.post(reverse("asso_stock_seuils", args=[stock.pk]), {
            "stock_min": 2,
            "stock_max": 40,
        })
        stock.refresh_from_db()
        self.assertFalse(stock.est_faible)

    def test_donation_receipt_and_distribution_sync_stock(self):
        don = self.create_donation(status="DISPONIBLE")
        res = services.reserver_don(don.pk, self.association)
        services.repondre_reservation(res.pk, Reservation.Statut.CONFIRMEE, self.donor)
        services.changer_statut_don(don.pk, Don.Statut.COLLECTE, self.donor)

        services.changer_statut_don(don.pk, Don.Statut.RECU, self.association)
        stock = Stock.objects.get(association=self.association, categorie=self.category)
        self.assertEqual(stock.quantite_actuelle, don.quantite)
        self.assertTrue(MouvementStock.objects.filter(stock=stock, don=don, type="ENTREE").exists())

        services.changer_statut_don(don.pk, Don.Statut.DISTRIBUE, self.association)
        stock.refresh_from_db()
        self.assertEqual(stock.quantite_actuelle, 0)
        self.assertTrue(MouvementStock.objects.filter(stock=stock, don=don, type="SORTIE").exists())

    def test_donation_qr_code_and_permissions(self):
        don = self.create_donation()
        self.client.force_login(self.donor)
        res = self.client.get(reverse("don_qr", args=[don.pk]))
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res["Content-Type"], "image/svg+xml")
        self.assertIn(b"<svg", res.content)

        # Un autre donateur ne peut pas voir le QR d'un don qui ne lui appartient pas
        other_donor = self.create_user("donateur", "other.donor@example.com")
        self.client.force_login(other_donor)
        self.assertEqual(self.client.get(reverse("don_qr", args=[don.pk])).status_code, 404)

    def test_admin_user_block_categories_and_signalements(self):
        admin = Utilisateur.objects.create_superuser("superadmin@example.com", PASSWORD, nom="Super Admin")
        self.client.force_login(admin)

        # Bloquer et débloquer le donateur
        self.client.post(reverse("admin_toggle_utilisateur", args=[self.donor.pk]))
        self.donor.refresh_from_db()
        self.assertFalse(self.donor.is_active)

        # Un utilisateur bloqué ne peut plus se connecter
        self.client.logout()
        login_res = self.client.post(reverse("login"), {
            "email": self.donor.email,
            "mot_de_passe": PASSWORD,
        })
        self.assertEqual(login_res.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

        # Débloquer
        self.client.force_login(admin)
        self.client.post(reverse("admin_toggle_utilisateur", args=[self.donor.pk]))
        self.donor.refresh_from_db()
        self.assertTrue(self.donor.is_active)

        # Création et désactivation d'une catégorie
        self.client.post(reverse("admin_categories"), {
            "nom": "Informatique",
            "description": "Ordinateurs et écrans",
        })
        cat = Categorie.objects.get(nom="Informatique")
        self.client.post(reverse("admin_toggle_categorie", args=[cat.pk]))
        cat.refresh_from_db()
        self.assertFalse(cat.active)

        # Signalement créé par un bénéficiaire et traité par l'admin
        req = self.create_request("EN_ATTENTE")
        self.client.force_login(self.beneficiary)
        sig_res = self.client.post(reverse("signalement_nouveau"), {
            "demande": req.pk,
            "motif": "Retard de contact",
            "description": "Aucun retour depuis 3 jours.",
        })
        self.assertRedirects(sig_res, reverse("demande_detail", args=[req.pk]))
        sig = Signalement.objects.get(auteur=self.beneficiary, demande=req)
        self.assertTrue(Notification.objects.filter(destinataire=admin, titre="Nouveau signalement").exists())

        self.client.force_login(admin)
        self.client.post(reverse("admin_traiter_signalement", args=[sig.pk]), {"statut": "TRAITE"})
        sig.refresh_from_db()
        self.assertEqual(sig.statut, "TRAITE")
        self.assertEqual(sig.traite_par, admin)
        self.assertTrue(Notification.objects.filter(
            destinataire=self.beneficiary, titre="Signalement traité",
        ).exists())

    def test_notifications_center_details_and_donation_lifecycle_notifications(self):
        don = self.create_donation(status="DISPONIBLE")
        res = services.reserver_don(don.pk, self.association)
        services.repondre_reservation(res.pk, Reservation.Statut.CONFIRMEE, self.donor)
        services.changer_statut_don(don.pk, Don.Statut.COLLECTE, self.donor)
        services.changer_statut_don(don.pk, Don.Statut.RECU, self.association)
        services.changer_statut_don(don.pk, Don.Statut.DISTRIBUE, self.association)

        donor_titles = set(Notification.objects.filter(destinataire=self.donor).values_list("titre", flat=True))
        self.assertIn(f"Don reçu : {don.titre}", donor_titles)
        self.assertIn(f"Don distribué : {don.titre}", donor_titles)
        asso_titles = set(Notification.objects.filter(destinataire=self.association).values_list("titre", flat=True))
        self.assertIn(f"Don remis : {don.titre}", asso_titles)

        notif = Notification.objects.filter(destinataire=self.donor, titre=f"Don distribué : {don.titre}").first()
        self.client.force_login(self.donor)

        # Page complète des notifications + filtre non lues
        list_res = self.client.get(reverse("notifications_list"))
        self.assertContains(list_res, notif.titre)
        unread_res = self.client.get(reverse("notifications_list") + "?filtre=non-lues")
        self.assertContains(unread_res, notif.titre)

        # Page détail enrichie avec les infos du don lié
        detail_res = self.client.get(reverse("notification_detail", args=[notif.pk]))
        self.assertContains(detail_res, "Don concerné")
        self.assertContains(detail_res, don.ref)
        self.assertContains(detail_res, "Voir les détails")

        # Le endpoint JSON de statut expose detail_url, open_url et date_label
        status_res = self.client.get(reverse("notifications_status"))
        self.assertEqual(status_res.status_code, 200)
        first = status_res.json()["notifications"][0]
        self.assertIn("detail_url", first)
        self.assertIn("open_url", first)
        self.assertIn("date_label", first)

    def test_publishing_donation_notifies_verified_associations(self):
        don = services.publier_don(
            self.donor,
            titre="Cartables scolaires",
            categorie=self.category,
            description="10 cartables neufs",
            quantite=10,
            etat="Neuf",
            localisation="Sfax",
        )
        self.assertTrue(Notification.objects.filter(
            destinataire=self.association,
            titre=f"Nouveau don disponible : {don.titre}",
            lien=reverse("don_detail", args=[don.pk]),
        ).exists())


class StockSyncTests(BaseTestCase):
    """Mise à jour automatique du stock à la réception / distribution des dons."""

    def deliver_to_association(self, don):
        res = services.reserver_don(don.pk, self.association)
        services.repondre_reservation(res.pk, Reservation.Statut.CONFIRMEE, self.donor)
        services.changer_statut_don(don.pk, Don.Statut.COLLECTE, self.donor)
        services.changer_statut_don(don.pk, Don.Statut.RECU, self.association)

    def test_received_donations_never_mix_with_manual_items(self):
        manuel = services.creer_stock(self.association, nom="Couvertures", categorie=self.category,
                                      quantite_actuelle=25, stock_min=10, stock_max=40)
        don = self.create_donation()
        self.deliver_to_association(don)

        manuel.refresh_from_db()
        self.assertEqual(manuel.quantite_actuelle, 25)
        recus = Stock.objects.get(association=self.association, nom="Alimentation (dons reçus)")
        self.assertEqual(recus.quantite_actuelle, don.quantite)

        services.changer_statut_don(don.pk, Don.Statut.DISTRIBUE, self.association)
        recus.refresh_from_db()
        manuel.refresh_from_db()
        self.assertEqual(recus.quantite_actuelle, 0)
        self.assertEqual(manuel.quantite_actuelle, 25)

    def test_donation_reserved_for_a_request_does_not_enter_association_stock(self):
        demande = self.create_request("VALIDE")
        demande.association = self.association
        demande.save()
        don = self.create_donation()
        res = services.reserver_don(don.pk, self.association, demande=demande)
        services.repondre_reservation(res.pk, Reservation.Statut.CONFIRMEE, self.donor)
        mission = services.creer_mission(don.pk, self.association)
        for code in ["ACCEPTE", "EN_ROUTE", "RECUPERE", "EN_LIVRAISON", "LIVRE"]:
            services.avancer_mission(mission.pk, code, self.logistician)

        don.refresh_from_db()
        self.assertEqual(don.statut, Don.Statut.RECU)
        self.assertFalse(MouvementStock.objects.filter(don=don).exists())
        self.assertFalse(Stock.objects.filter(association=self.association).exists())

    def test_mission_delivery_without_request_enters_stock_once(self):
        don = self.create_donation()
        res = services.reserver_don(don.pk, self.association)
        services.repondre_reservation(res.pk, Reservation.Statut.CONFIRMEE, self.donor)
        mission = services.creer_mission(don.pk, self.association)
        for code in ["ACCEPTE", "EN_ROUTE", "RECUPERE", "EN_LIVRAISON", "LIVRE"]:
            services.avancer_mission(mission.pk, code, self.logistician)

        self.assertEqual(MouvementStock.objects.filter(don=don, type="ENTREE").count(), 1)
        # Appeler la synchronisation une seconde fois ne compte pas le don deux fois.
        services.synchroniser_stock_don(don, MouvementStock.Type.ENTREE, self.association, self.association)
        self.assertEqual(MouvementStock.objects.filter(don=don, type="ENTREE").count(), 1)
        stock = Stock.objects.get(association=self.association)
        self.assertEqual(stock.quantite_actuelle, don.quantite)


class ApiStockTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.api = APIClient()
        self.api.force_authenticate(self.association)

    def test_create_list_move_and_thresholds(self):
        r = self.api.post("/api/stock/", {"nom": "Riz", "categorie": self.category.pk,
                                          "quantite_actuelle": 10, "stock_min": 5, "stock_max": 50}, format="json")
        self.assertEqual(r.status_code, 201)
        pk = r.data["id"]
        self.assertEqual(self.api.get("/api/stock/").data["count"], 1)

        r = self.api.post(f"/api/stock/{pk}/mouvement/", {"type": "SORTIE", "quantite": 7}, format="json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.data["quantite_actuelle"], 3)
        self.assertTrue(r.data["est_faible"])

        r = self.api.post(f"/api/stock/{pk}/mouvement/", {"type": "SORTIE", "quantite": 99}, format="json")
        self.assertEqual(r.status_code, 400)

        r = self.api.patch(f"/api/stock/{pk}/", {"stock_min": 2}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual((r.data["stock_min"], r.data["stock_max"]), (2, 50))
        self.assertFalse(r.data["est_faible"])

        mouvements = self.api.get(f"/api/stock/mouvements/?stock={pk}").data["results"]
        self.assertEqual([m["type"] for m in mouvements], ["SORTIE", "ENTREE"])

    def test_other_users_cannot_touch_stock(self):
        stock = services.creer_stock(self.association, nom="Riz", categorie=self.category, quantite_actuelle=5)
        autre = self.create_user("association", "autre@example.com")
        self.api.force_authenticate(autre)
        self.assertEqual(self.api.get(f"/api/stock/{stock.pk}/").status_code, 404)
        r = self.api.post(f"/api/stock/{stock.pk}/mouvement/", {"type": "SORTIE", "quantite": 1}, format="json")
        self.assertEqual(r.status_code, 404)
        self.api.force_authenticate(self.donor)
        self.assertEqual(self.api.get("/api/stock/").status_code, 403)
        r = self.api.post("/api/stock/", {"nom": "X", "categorie": self.category.pk}, format="json")
        self.assertEqual(r.status_code, 403)


class ApiQrSignalementAdminTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.api = APIClient()
        self.admin = Utilisateur.objects.create_superuser("admin@example.com", PASSWORD, nom="Admin")

    def test_qr_code_follows_donation_visibility(self):
        don = self.create_donation()
        self.api.force_authenticate(self.donor)
        r = self.api.get(f"/api/dons/{don.pk}/qr/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["Content-Type"], "image/svg+xml")
        self.assertIn(b"<svg", r.content)

        self.api.force_authenticate(self.create_user("donateur", "other-donor@example.com"))
        self.assertEqual(self.api.get(f"/api/dons/{don.pk}/qr/").status_code, 404)
        self.api.force_authenticate(self.beneficiary)
        self.assertEqual(self.api.get(f"/api/dons/{don.pk}/qr/").status_code, 403)

    def test_web_qr_code_still_works(self):
        don = self.create_donation()
        self.client.force_login(self.donor)
        r = self.client.get(reverse("don_qr", args=[don.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"<svg", r.content)

    def test_report_lifecycle(self):
        demande = self.create_request("EN_ATTENTE")
        self.api.force_authenticate(self.beneficiary)
        r = self.api.post("/api/signalements/", {"motif": "Erreur", "demande": demande.pk}, format="json")
        self.assertEqual(r.status_code, 201)
        pk = r.data["id"]
        self.assertTrue(Notification.objects.filter(destinataire=self.admin, titre="Nouveau signalement").exists())

        # On ne peut pas signaler un don que l'on ne voit pas.
        don = self.create_donation()
        r = self.api.post("/api/signalements/", {"motif": "X", "don": don.pk}, format="json")
        self.assertEqual(r.status_code, 404)

        self.assertEqual(self.api.post(f"/api/signalements/{pk}/traiter/", {"statut": "TRAITE"}, format="json").status_code, 403)
        self.api.force_authenticate(self.admin)
        self.assertEqual(self.api.get("/api/signalements/?statut=OUVERT").data["count"], 1)
        r = self.api.post(f"/api/signalements/{pk}/traiter/", {"statut": "TRAITE"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["statut"], "TRAITE")
        self.assertEqual(self.api.post("/api/signalements/999/traiter/", {"statut": "TRAITE"}, format="json").status_code, 404)

        self.api.force_authenticate(self.beneficiary)
        self.assertEqual(self.api.get("/api/signalements/").data["count"], 1)

    def test_admin_actions(self):
        self.api.force_authenticate(self.donor)
        self.assertEqual(self.api.post(f"/api/admin/utilisateurs/{self.logistician.pk}/statut/").status_code, 403)

        self.api.force_authenticate(self.admin)
        r = self.api.post(f"/api/admin/utilisateurs/{self.logistician.pk}/statut/")
        self.assertEqual((r.status_code, r.data["is_active"]), (200, False))
        self.assertEqual(self.api.post(f"/api/admin/utilisateurs/{self.admin.pk}/statut/").status_code, 400)

        r = self.api.post("/api/admin/categories/", {"nom": "Hygiène"}, format="json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(self.api.post("/api/admin/categories/", {"nom": "hygiène"}, format="json").status_code, 400)
        r = self.api.post(f"/api/admin/categories/{r.data['id']}/statut/")
        self.assertFalse(r.data["active"])

        self.set_pending(self.association)
        profil = ProfilAssociation.objects.get(utilisateur=self.association)
        r = self.api.post(f"/api/admin/associations/{profil.pk}/verification/", {"statut": "VERIFIEE"}, format="json")
        self.assertEqual(r.data["statut_verification"], "VERIFIEE")


# BF11 — confirmation d'une étape par QR code ou référence

class QrScanTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.api = APIClient()
        self.don = self.create_donation()
        self.qr = f"{self.don.ref} | http://testserver/dons/{self.don.pk}/"

    def tearDown(self):
        activate("fr")
        super().tearDown()

    def prepare(self, jusqu_a="CREE", demande=None):
        """Don réservé et accepté, avec une mission avancée jusqu'à l'étape donnée."""
        reservation = services.reserver_don(self.don.pk, self.association, demande=demande)
        services.repondre_reservation(reservation.pk, "CONFIRMEE", self.donor)
        mission = services.creer_mission(self.don.pk, self.association)
        while mission.statut != jusqu_a:
            mission = services.avancer_mission(
                mission.pk, services.ETAPE_SUIVANTE[mission.statut][0], self.logistician)
        return mission

    def linked_request(self):
        demande = self.create_request("VALIDE")
        demande.association = self.association
        demande.save()
        return demande

    def scan(self, user, code=None):
        self.api.force_authenticate(user)
        return self.api.post(reverse("api:scan"), {"code": self.qr if code is None else code}, format="json")

    def test_qr_content_is_what_the_scan_reads(self):
        from unittest.mock import patch

        import qrcode
        with patch("core.services.qrcodes.qrcode.make", wraps=qrcode.make) as make:
            services.qr_code_don_svg(self.don, "http://testserver/x")
        self.assertEqual(services.qrcodes.lire_code(make.call_args[0][0]), (self.don.ref, "Confirmé par QR code"))

    def test_reference_is_printed_under_the_qr_code(self):
        svg = services.qr_code_don_svg(self.don, "http://testserver/x").decode()
        self.assertIn(f">{self.don.ref}</text>", svg)

    def test_driver_scan_confirms_collection(self):
        mission = self.prepare("EN_ROUTE")
        r = self.scan(self.logistician)
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual((r.data["operation"], r.data["don"]["statut"]), ("COLLECTE", "COLLECTE"))
        self.assertEqual(r.data["mission"], {"id": mission.pk, "statut": "RECUPERE"})
        for objet in (mission, self.don):
            trace = services.historique(objet).last()
            self.assertEqual((trace.acteur, trace.commentaire), (self.logistician, "Confirmé par QR code"))
        # Second scan : refusé, rien ne change.
        self.assertEqual(self.scan(self.logistician).status_code, 400)
        mission.refresh_from_db()
        self.assertEqual(mission.statut, "RECUPERE")

    def test_driver_must_have_left_and_cannot_confirm_delivery_by_scan(self):
        mission = self.prepare("ACCEPTE")
        self.assertEqual(self.scan(self.logistician).status_code, 400)
        for code in ("EN_ROUTE", "RECUPERE", "EN_LIVRAISON"):
            services.avancer_mission(mission.pk, code, self.logistician)
        self.assertEqual(self.scan(self.logistician).status_code, 400)
        mission.refresh_from_db()
        self.assertEqual(mission.statut, "EN_LIVRAISON")

    def test_association_scan_confirms_delivery_once(self):
        mission = self.prepare("EN_ROUTE")
        self.assertEqual(self.scan(self.association).status_code, 400)  # pas encore en livraison
        services.avancer_mission(mission.pk, "RECUPERE", self.logistician)
        self.assertEqual(self.scan(self.association).status_code, 400)
        services.avancer_mission(mission.pk, "EN_LIVRAISON", self.logistician)
        r = self.scan(self.association)
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual((r.data["operation"], r.data["don"]["statut"]), ("LIVRAISON", "RECU"))
        mission.refresh_from_db()
        self.assertEqual((mission.statut, mission.livreur), ("LIVRE", self.logistician))
        self.assertIsNotNone(mission.date_livraison)
        self.assertEqual(self.scan(self.association).status_code, 400)
        self.assertEqual(MouvementStock.objects.filter(don=self.don, type="ENTREE").count(), 1)
        self.assertTrue(Notification.objects.filter(
            destinataire=self.logistician, titre="Livraison confirmée").exists())
        self.assertFalse(Notification.objects.filter(destinataire=self.association, titre="Don livré").exists())

    def test_association_scan_after_direct_handover(self):
        reservation = services.reserver_don(self.don.pk, self.association)
        services.repondre_reservation(reservation.pk, "CONFIRMEE", self.donor)
        self.assertEqual(self.scan(self.association).status_code, 400)
        services.changer_statut_don(self.don.pk, "COLLECTE", self.donor)
        r = self.scan(self.association)
        self.assertEqual((r.status_code, r.data["don"]["statut"], r.data["mission"]), (200, "RECU", None))

    def test_beneficiary_scan_confirms_request_and_mission(self):
        demande = self.linked_request()
        mission = self.prepare("RECUPERE", demande)
        self.assertEqual(self.scan(self.beneficiary).status_code, 400)
        services.avancer_mission(mission.pk, "EN_LIVRAISON", self.logistician)
        r = self.scan(self.beneficiary)
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["demande"], {"id": demande.pk, "statut": "RECU"})
        self.assertEqual(r.data["mission"]["statut"], "LIVRE")
        self.don.refresh_from_db()
        self.assertEqual(self.don.statut, "RECU")
        self.assertEqual(services.historique(demande).last().commentaire, "Confirmé par QR code")
        self.assertTrue(Notification.objects.filter(
            destinataire=self.donor, message__contains="livré au bénéficiaire").exists())
        self.assertEqual(self.scan(self.beneficiary).status_code, 400)

    def test_beneficiary_can_confirm_after_the_association_received_it(self):
        demande = self.linked_request()
        self.prepare("EN_LIVRAISON", demande)
        self.assertEqual(self.scan(self.association).status_code, 200)
        r = self.scan(self.beneficiary)
        self.assertEqual((r.status_code, r.data["mission"]), (200, None))
        demande.refresh_from_db()
        self.assertEqual(demande.statut, "RECU")

    def test_unknown_code_and_other_peoples_donation_look_the_same(self):
        mission = self.prepare("EN_ROUTE", self.linked_request())
        autres = [
            self.create_user("logistique", "driver2@example.com"),
            self.create_user("association", "asso2@example.com"),
            self.create_user("beneficiaire", "benef2@example.com"),
        ]
        for user in autres:
            reel, inconnu = self.scan(user), self.scan(user, "RAHMA-DON-2020-9999")
            self.assertEqual((reel.status_code, inconnu.status_code), (404, 404))
            self.assertEqual(reel.data, inconnu.data)
        admin = Utilisateur.objects.create_superuser("admin@example.com", PASSWORD, nom="Admin")
        for user in (self.donor, admin):
            self.assertEqual(self.scan(user).status_code, 403)
        self.api.force_authenticate(None)
        self.assertEqual(self.api.post(reverse("api:scan"), {"code": self.qr}, format="json").status_code, 401)
        mission.refresh_from_db()
        self.assertEqual(mission.statut, "EN_ROUTE")

    def test_typed_reference_is_tolerant(self):
        annee, numero = self.don.ref.split("-")[2:]
        for saisie in (self.don.ref, f"  {self.don.ref.lower()} ", f"rahma don {annee} {numero}",
                       f"RAHMA-DON-{annee}-{int(numero)}"):
            self.assertEqual(services.qrcodes.lire_code(saisie), (self.don.ref, "Confirmé par saisie du code"), saisie)
        for invalide in ("", "   ", "|"):
            self.assertEqual(self.scan(self.logistician, invalide).status_code, 400)
        self.assertEqual(self.scan(self.logistician, "n'importe quoi").status_code, 404)

    def test_web_page_confirms_and_shows_errors(self):
        mission = self.prepare("EN_ROUTE")
        self.client.force_login(self.logistician)
        self.assertContains(self.client.get(reverse("mission_detail", args=[mission.pk])), reverse("scanner"))
        page = self.client.post(reverse("scanner"), {"code": "RAHMA-DON-2020-9999"})
        self.assertContains(page, "Aucun don à confirmer ne correspond à ce code.")
        self.assertContains(page, 'value="RAHMA-DON-2020-9999"')
        r = self.client.post(reverse("scanner"), {"code": self.don.ref})
        self.assertRedirects(r, reverse("mission_detail", args=[mission.pk]))
        services.avancer_mission(mission.pk, "EN_LIVRAISON", self.logistician)
        self.client.force_login(self.association)
        r = self.client.post(reverse("scanner"), {"code": self.qr}, follow=True)
        self.assertRedirects(r, reverse("don_detail", args=[self.don.pk]))
        self.assertContains(r, "Livraison confirmée.")
        self.assertContains(r, "Confirmé par QR code")
        self.client.force_login(self.donor)
        self.assertRedirects(self.client.get(reverse("scanner")), reverse("dashboard"))

    def test_web_beneficiary_in_arabic(self):
        demande = self.linked_request()
        self.prepare("EN_LIVRAISON", demande)
        self.client.force_login(self.beneficiary)
        self.client.post(reverse("set_language"), {"language": "ar", "next": "/"})
        self.assertContains(self.client.get(reverse("scanner")), "مسح رمز QR")
        r = self.client.post(reverse("scanner"), {"code": self.don.ref}, follow=True)
        self.assertRedirects(r, reverse("demande_detail", args=[demande.pk]))
        self.assertContains(r, "تم التأكيد بإدخال الرمز")


# BF4 + BF6 — réservations et missions via l'API mobile

class ApiReservationMissionTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.api = APIClient()
        self.don = self.create_donation()

    def as_user(self, user):
        self.api.force_authenticate(user)

    def reserve(self):
        self.as_user(self.association)
        r = self.api.post(reverse("api:don_statut", args=[self.don.pk]), {"statut": "RESERVE"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        return Reservation.objects.get(don=self.don)

    def confirm(self, reservation):
        self.as_user(self.donor)
        return self.api.post(reverse("api:reservation_reponse", args=[reservation.pk]),
                             {"statut": "CONFIRMEE"}, format="json")

    def create_mission(self):
        self.as_user(self.association)
        r = self.api.post(reverse("api:missions"), {"don": self.don.pk}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        return r.data

    # --- Réservations (BF4) ---

    def test_donor_lists_and_accepts_reservation(self):
        reservation = self.reserve()
        self.as_user(self.donor)
        r = self.api.get(reverse("api:reservations"), {"statut": "EN_ATTENTE"})
        self.assertEqual([x["id"] for x in r.data["results"]], [reservation.pk])
        self.assertEqual(r.data["results"][0]["association"]["id"], self.association.pk)
        r = self.confirm(reservation)
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["statut"], "CONFIRMEE")
        self.assertIsNotNone(r.data["date_reponse"])
        # Une seule réponse possible.
        self.assertEqual(self.confirm(reservation).status_code, 400)
        detail = self.api.get(reverse("api:reservation_detail", args=[reservation.pk])).data
        self.assertEqual(detail["historique"][-1]["nouveau_statut"], "CONFIRMEE")
        # L'association la voit aussi, confirmée.
        self.as_user(self.association)
        r = self.api.get(reverse("api:reservations"), {"statut": "CONFIRMEE"})
        self.assertEqual(r.data["count"], 1)

    def test_donor_refuses_reservation_and_donation_is_available_again(self):
        reservation = self.reserve()
        self.as_user(self.donor)
        r = self.api.post(reverse("api:reservation_reponse", args=[reservation.pk]),
                          {"statut": "REFUSEE"}, format="json")
        self.assertEqual(r.data["statut"], "REFUSEE")
        self.don.refresh_from_db()
        self.assertEqual(self.don.statut, "DISPONIBLE")

    def test_reservation_privacy_and_rights(self):
        reservation = self.reserve()
        url = reverse("api:reservation_reponse", args=[reservation.pk])
        # L'association ne peut pas répondre à sa propre réservation.
        self.assertEqual(self.api.post(url, {"statut": "CONFIRMEE"}, format="json").status_code, 403)
        # Un autre donateur ne la voit pas.
        self.as_user(self.create_user("donateur", "other-donor@example.com"))
        self.assertEqual(self.api.get(reverse("api:reservations")).data["count"], 0)
        self.assertEqual(self.api.get(reverse("api:reservation_detail", args=[reservation.pk])).status_code, 404)
        self.assertEqual(self.api.post(url, {"statut": "CONFIRMEE"}, format="json").status_code, 404)
        # Statut invalide.
        self.as_user(self.donor)
        self.assertEqual(self.api.post(url, {"statut": "ANNULEE"}, format="json").status_code, 400)
        # Bénéficiaire et livreur : rien.
        for user in (self.beneficiary, self.logistician):
            self.as_user(user)
            self.assertEqual(self.api.get(reverse("api:reservations")).data["count"], 0)

    # --- Missions (BF6) ---

    def test_mission_requires_confirmed_reservation(self):
        self.reserve()
        r = self.api.post(reverse("api:missions"), {"don": self.don.pk}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.api.post(reverse("api:missions"), {"don": 999999}, format="json").status_code, 404)
        self.as_user(self.logistician)
        self.assertEqual(self.api.post(reverse("api:missions"), {"don": self.don.pk}, format="json").status_code, 403)

    def test_full_delivery_through_api(self):
        self.confirm(self.reserve())
        mission = self.create_mission()
        self.assertEqual(mission["statut"], "CREE")
        self.assertEqual(mission["etape_suivante"]["statut"], "ACCEPTE")
        # Une seule mission par don.
        self.assertEqual(self.api.post(reverse("api:missions"), {"don": self.don.pk}, format="json").status_code, 400)

        self.as_user(self.logistician)
        r = self.api.get(reverse("api:missions"))  # onglet « dispo » par défaut
        self.assertEqual([m["id"] for m in r.data["results"]], [mission["id"]])
        url = reverse("api:mission_avancer", args=[mission["id"]])
        # Étape sautée : refusée.
        self.assertEqual(self.api.post(url, {"statut": "LIVRE"}, format="json").status_code, 400)
        for code in ("ACCEPTE", "EN_ROUTE", "RECUPERE", "EN_LIVRAISON", "LIVRE"):
            r = self.api.post(url, {"statut": code}, format="json")
            self.assertEqual(r.status_code, 200, (code, r.data))
            self.assertEqual(r.data["statut"], code)
        self.assertEqual(r.data["livreur"]["id"], self.logistician.pk)
        self.assertIsNone(r.data["etape_suivante"])
        self.assertIsNotNone(r.data["date_livraison"])

        self.assertEqual(self.api.get(reverse("api:missions")).data["count"], 0)
        self.assertEqual(self.api.get(reverse("api:missions"), {"onglet": "terminees"}).data["count"], 1)
        detail = self.api.get(reverse("api:mission_detail", args=[mission["id"]])).data
        self.assertEqual([h["nouveau_statut"] for h in detail["historique"]][-1], "LIVRE")
        self.don.refresh_from_db()
        self.assertEqual(self.don.statut, "RECU")

        self.as_user(self.association)
        self.assertEqual(self.api.get(reverse("api:missions"), {"statut": "LIVRE"}).data["count"], 1)

    def test_mission_assigned_to_another_driver_is_hidden(self):
        self.confirm(self.reserve())
        mission = self.create_mission()
        self.as_user(self.logistician)
        self.api.post(reverse("api:mission_avancer", args=[mission["id"]]), {"statut": "ACCEPTE"}, format="json")
        self.assertEqual(self.api.get(reverse("api:missions"), {"onglet": "mes"}).data["count"], 1)

        self.as_user(self.create_user("logistique", "other-driver@example.com"))
        self.assertEqual(self.api.get(reverse("api:missions")).data["count"], 0)
        self.assertEqual(self.api.get(reverse("api:mission_detail", args=[mission["id"]])).status_code, 404)
        r = self.api.post(reverse("api:mission_avancer", args=[mission["id"]]), {"statut": "EN_ROUTE"}, format="json")
        self.assertEqual(r.status_code, 404)

        for user in (self.donor, self.beneficiary):
            self.as_user(user)
            self.assertEqual(self.api.get(reverse("api:missions")).data["count"], 0)
