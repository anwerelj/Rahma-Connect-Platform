"""L'application mobile et le site partagent la même base : ce qui est fait d'un côté se voit de l'autre."""

import base64
import io

from django.core import mail
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from PIL import Image
from rest_framework.test import APIClient

from core import services
from core.models import Categorie, DemandeAide, Don, Mission, Notification, ProfilAssociation, Reservation, Stock, Utilisateur

MDP = "Test-Pass-2026"


class MobileTest(TestCase):
    def setUp(self):
        cache.clear()
        self.cat = Categorie.objects.create(nom="Alimentation")
        for role, nom in (("donateur", "don"), ("association", "asso"), ("beneficiaire", "benef"), ("logistique", "liv")):
            user = services.inscrire_utilisateur(nom=nom, email=f"{nom}@x.tn", password=MDP, role=role, ville="Tunis")
            setattr(self, nom, user)
        ProfilAssociation.objects.filter(utilisateur=self.asso).update(statut_verification="VERIFIEE")
        self.admin = Utilisateur.objects.create_superuser(email="admin@x.tn", password=MDP, nom="Admin")

    def app(self, user, methode, chemin, data=None, code=200, **options):
        client = APIClient()
        client.force_authenticate(user)
        r = getattr(client, methode)(f"/api/mobile{chemin}", data, **{"format": "json", **options})
        self.assertEqual(r.status_code, code, getattr(r, "data", r))
        return r.data

    def don_mobile(self, **champs):
        return self.app(self.don, "post", "/donations/", {
            "title": "Riz", "category": self.cat.pk, "quantity": 10, "condition": "Emballé", "address": "Sfax",
            **champs}, 201)

    def demande_validee(self):
        d = self.app(self.benef, "post", "/requests/", {
            "title": "Riz", "category": self.cat.pk, "reason": "Famille", "quantity": 5, "urgency": 4}, 201)
        self.app(self.asso, "post", f"/requests/{d['id']}/validate/")
        return d["id"]

    def reservation_confirmee(self, **cible):
        don = self.don_mobile()
        r = self.app(self.asso, "post", "/reservations/", {"donation": don["id"], **cible}, 201)
        self.app(self.don, "post", f"/reservations/{r['id']}/confirm/")
        return don, r["id"]


class CompteTests(MobileTest):
    def test_connexion_avec_un_compte_du_site(self):
        r = APIClient().post("/api/mobile/auth/login/", {"email": "asso@x.tn", "password": MDP}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual((r.data["user"]["role"], r.data["user"]["is_verified"]), ("association", True))
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {r.data['access']}")
        self.assertEqual(client.get("/api/mobile/auth/me/").data["full_name"], "asso")
        self.assertEqual(client.get("/api/auth/me/").status_code, 200)  # même jeton pour l'API d'origine

    def test_compte_cree_sur_mobile_utilisable_sur_le_site(self):
        r = APIClient().post("/api/mobile/auth/register/", {
            "email": "neuf@x.tn", "password": MDP, "full_name": "Neuf", "role": "donor"}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.client.post("/connexion/", {"email": "neuf@x.tn", "mot_de_passe": MDP})
        self.assertEqual(self.client.get("/mes-dons/").status_code, 200)

    def test_inscription_admin_interdite(self):
        r = APIClient().post("/api/mobile/auth/register/", {
            "email": "a@x.tn", "password": MDP, "full_name": "A", "role": "admin"}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_profil_gps_et_adresse(self):
        me = self.app(self.don, "patch", "/auth/me/", {
            "full_name": "Ali", "address": "Rue 1, Sousse", "latitude": 35.82561234567, "longitude": 10.6360987654})
        self.assertEqual((me["latitude"], me["longitude"]), (35.825612, 10.636099))
        self.don.refresh_from_db()
        self.assertEqual((self.don.nom, self.don.ville), ("Ali", "Sousse"))
        self.app(self.don, "patch", "/auth/me/", {"latitude": 3}, 400)

    def test_nouvelle_adresse_sans_gps_deplace_la_position(self):
        me = self.app(self.don, "patch", "/auth/me/", {"address": "Sfax"})
        self.assertEqual(me["latitude"], 34.7406)

    def test_mot_de_passe(self):
        self.assertIn("access", self.app(self.don, "post", "/auth/change-password/", {
            "old_password": MDP, "new_password": "Autre-Pass-2027"}))
        self.app(self.don, "post", "/auth/change-password/", {"old_password": "x", "new_password": "Encore-2028x"}, 400)
        self.app(self.don, "post", "/auth/change-password/", {"old_password": "Autre-Pass-2027", "new_password": "1"}, 400)
        mail.outbox.clear()
        self.assertEqual(APIClient().post("/api/mobile/auth/forgot-password/", {"email": "don@x.tn"}).status_code, 200)
        self.assertIn("/reinitialisation-mot-de-passe/", mail.outbox[0].body)

    def test_jeton_obligatoire(self):
        for chemin in ("donations", "requests", "admin/users", "dashboard", "categories"):
            self.assertEqual(APIClient().get(f"/api/mobile/{chemin}/").status_code, 401)


class ParcoursTests(MobileTest):
    def test_parcours_complet_avec_livreur(self):
        demande = self.demande_validee()
        self.assertEqual(DemandeAide.objects.get(pk=demande).association, self.asso)
        don = self.don_mobile()
        propositions = self.app(self.asso, "get", f"/requests/{demande}/matches/")
        self.assertEqual(propositions[0]["donation"]["id"], don["id"])
        self.assertEqual(self.app(self.asso, "get", f"/donations/{don['id']}/candidates/")[0]["type"], "request")
        r = self.app(self.asso, "post", "/reservations/", {"donation": don["id"], "request": demande}, 201)["id"]

        # Le donateur accepte SUR LE SITE.
        self.client.force_login(self.don)
        self.client.post("/action/", {"kind": "reservation", "pk": r, "code": "CONFIRMEE", "next": "/"})
        vue = self.app(self.asso, "get", "/reservations/")["results"][0]
        self.assertEqual((vue["status"], vue["delivery_status"]), ("CONFIRMED", None))

        self.app(self.asso, "post", f"/reservations/{r}/request-delivery/")
        self.app(self.don, "post", f"/reservations/{r}/handover/", code=400)
        m = self.app(self.liv, "get", "/deliveries/?scope=available")["results"][0]["id"]
        self.app(self.liv, "post", f"/deliveries/{m}/accept/")
        self.app(self.liv, "post", f"/deliveries/{m}/status/", {"status": "EN_ROUTE"})
        self.app(self.liv, "post", f"/deliveries/{m}/status/", {"status": "PICKED_UP"}, 400)
        self.app(self.liv, "post", f"/deliveries/{m}/status/", {"status": "PICKED_UP", "qr": "RAHMA-DON-2020-0001"}, 400)
        self.app(self.liv, "get", f"/donations/{don['id']}/payload/", code=403)
        qr = self.app(self.don, "get", f"/donations/{don['id']}/payload/")
        Image.open(io.BytesIO(base64.b64decode(qr["image"].split(",")[1]))).verify()
        self.app(self.liv, "post", f"/deliveries/{m}/status/", {
            "status": "PICKED_UP", "qr": f"{don['reference']} | http://site/dons/{don['id']}/"})
        self.app(self.liv, "post", f"/deliveries/{m}/status/", {"status": "IN_DELIVERY"})
        self.app(self.liv, "get", f"/donations/{don['id']}/payload/")
        self.app(self.asso, "post", f"/reservations/{r}/receive/", code=400)
        fin = self.app(self.asso, "post", f"/reservations/{r}/receive/", {"qr": don["reference"]})
        self.assertEqual((fin["status"], fin["delivery_status"]), ("COMPLETED", "DELIVERED"))
        self.assertTrue(self.app(self.benef, "get", f"/requests/{demande}/")["can_confirm"])
        self.app(self.benef, "post", f"/requests/{demande}/confirm-received/", {"qr": don["reference"]})

        self.assertEqual(DemandeAide.objects.get(pk=demande).statut, "RECU")
        self.assertEqual(Mission.objects.get(pk=m).statut, "LIVRE")
        self.assertEqual(self.app(self.admin, "get", "/impact/")["beneficiaries_helped"], 1)
        self.assertEqual(self.app(self.asso, "get", "/beneficiaries/")[0]["received"], 1)
        self.assertEqual(self.app(self.benef, "get", f"/requests/{demande}/history/")[-1]["to_status"], "RECEIVED")

    def test_sans_livreur_le_besoin_et_le_stock_suivent(self):
        besoin = self.app(self.asso, "post", "/needs/", {
            "title": "Riz", "category": self.cat.pk, "quantity": 8, "urgency": 3}, 201)["id"]
        don, r = self.reservation_confirmee(need=besoin)
        self.app(self.asso, "post", f"/reservations/{r}/receive/", code=400)
        self.app(self.don, "post", f"/reservations/{r}/handover/")
        self.app(self.asso, "post", f"/reservations/{r}/receive/")
        self.assertEqual(self.app(self.asso, "get", f"/needs/{besoin}/")["status"], "FULFILLED")
        self.assertEqual(self.app(self.asso, "get", "/inventory/")["results"][0]["current"], 10)
        self.app(self.asso, "post", f"/reservations/{r}/distribute/")
        self.assertEqual(Stock.objects.get().quantite_actuelle, 0)
        self.assertEqual(Don.objects.get(pk=don["id"]).statut, "DISTRIBUE")

    def test_refus_du_donateur(self):
        don = self.don_mobile()
        r = self.app(self.asso, "post", "/reservations/", {"donation": don["id"]}, 201)["id"]
        self.app(self.don, "post", f"/reservations/{r}/refuse/")
        self.assertEqual(Don.objects.get(pk=don["id"]).statut, "DISPONIBLE")


class DonTests(MobileTest):
    def test_don_du_site_visible_sur_mobile_et_inversement(self):
        don = self.don_mobile()
        self.client.force_login(self.don)
        self.assertContains(self.client.get("/mes-dons/"), don["reference"])
        services.publier_don(self.don, titre="Depuis le site", categorie=self.cat, description="x", quantite=1,
                             etat="Bon", localisation="Tunis")
        titres = [d["title"] for d in self.app(self.asso, "get", "/donations/")["results"]]
        self.assertCountEqual(titres, ["Riz", "Depuis le site"])

    def test_formulaire_avec_photo_puis_modification(self):
        image = io.BytesIO()
        Image.new("RGB", (30, 30), "red").save(image, "PNG")
        photo = SimpleUploadedFile("p.png", image.getvalue(), "image/png")
        champs = {"title": "Pain", "category": str(self.cat.pk), "description": "", "quantity": "3",
                  "condition": "Frais", "address": "Tunis", "expiry_date": "", "latitude": "36.80651234567",
                  "longitude": "10.1815", "photo": photo}
        don = self.app(self.don, "post", "/donations/", champs, 201, format="multipart")
        self.assertTrue(don["photo"].startswith("http://testserver/media/dons/"))
        self.assertIsNone(don["expiry_date"])
        don = self.app(self.don, "patch", f"/donations/{don['id']}/", {"title": "Pain frais", "expiry_date": ""},
                       format="multipart")
        self.assertEqual((don["title"], len(don["photos"])), ("Pain frais", 1))
        Don.objects.get(pk=don["id"]).photo.delete()

    def test_position_approximative_avant_reservation(self):
        don = self.don_mobile(latitude=34.740612, longitude=10.760398)
        vu = self.app(self.asso, "get", f"/donations/{don['id']}/")
        self.assertEqual((vu["address"], vu["latitude"]), ("", 34.74))
        proches = self.app(self.asso, "get", "/donations/?lat=36.8&lng=10.18&radius_km=20")
        self.assertEqual(proches["count"], 0)

    def test_annulation_et_moderation(self):
        a, b = self.don_mobile()["id"], self.don_mobile()["id"]
        self.app(self.don, "delete", f"/donations/{a}/", code=204)
        self.app(self.asso, "post", f"/donations/{b}/remove/", {"reason": "x"}, 403)
        self.app(self.admin, "post", f"/donations/{b}/remove/", {"reason": "Périmé"})
        self.assertEqual(Don.objects.filter(statut="ANNULE").count(), 2)
        self.assertTrue(Notification.objects.filter(destinataire=self.don, message__contains="Périmé").exists())


class DroitsTests(MobileTest):
    def test_chacun_ses_donnees(self):
        autre = services.inscrire_utilisateur(nom="b", email="b@x.tn", password=MDP, role="association", ville="Sfax")
        don, r = self.reservation_confirmee()
        for user in (autre, self.benef, self.liv):
            self.app(user, "get", f"/donations/{don['id']}/", code=404)
            self.app(user, "post", f"/reservations/{r}/request-delivery/", code=404)
        demande = self.demande_validee()
        self.app(autre, "get", f"/requests/{demande}/", code=404)
        self.app(autre, "post", "/reservations/", {"donation": self.don_mobile()["id"]}, 403)  # non vérifiée
        for user in (self.don, self.asso, self.benef, self.liv):
            self.app(user, "get", "/admin/users/", code=403)
            self.app(user, "get", "/admin/stats/", code=403)
            self.app(user, "post", f"/admin/users/{autre.pk}/verify/", code=403)

    def test_identite_du_beneficiaire_masquee_avant_validation(self):
        self.app(self.benef, "post", "/requests/", {
            "title": "Riz", "category": self.cat.pk, "reason": "Famille", "quantity": 5}, 201)
        vue = self.app(self.asso, "get", "/requests/?status=PENDING")["results"][0]
        self.assertIsNone(vue["beneficiary_name"])

    def test_tableaux_de_bord(self):
        self.demande_validee()
        self.reservation_confirmee()
        for user in (self.don, self.asso, self.benef, self.liv, self.admin):
            self.app(user, "get", "/dashboard/")
            self.app(user, "get", "/notifications/")
            self.app(user, "get", "/notifications/unread-count/")
        self.app(self.admin, "get", "/admin/stats/")
        self.assertTrue(self.app(self.admin, "get", "/admin/activity/?kind=donation"))
        for liste in ("donations", "requests", "deliveries", "reservations", "needs", "inventory", "reports"):
            self.app(self.admin, "get", f"/{liste}/?q=riz")

    def test_administration_des_comptes(self):
        u = self.app(self.admin, "post", "/admin/users/", {
            "email": "n@x.tn", "password": MDP, "full_name": "N", "role": "association"}, 201)
        self.assertTrue(u["is_verified"])
        self.app(self.admin, "post", f"/admin/users/{u['id']}/unverify/")
        self.app(self.admin, "post", f"/admin/users/{u['id']}/block/")
        self.app(self.admin, "post", f"/admin/users/{u['id']}/block/")  # deux fois : reste bloqué
        self.assertFalse(Utilisateur.objects.get(pk=u["id"]).is_active)
        self.app(self.admin, "patch", f"/admin/users/{u['id']}/", {"full_name": "M", "password": "Nouveau-2027x"})
        self.assertTrue(Utilisateur.objects.get(pk=u["id"]).check_password("Nouveau-2027x"))
        self.app(self.admin, "post", f"/admin/users/{self.admin.pk}/block/", code=400)

    def test_stock_categories_signalements(self):
        s = self.app(self.asso, "post", "/inventory/", {
            "name": "Lait", "category": self.cat.pk, "current": 5, "minimum": 2, "maximum": 9}, 201)
        s = self.app(self.asso, "patch", f"/inventory/{s['id']}/", {"current": 1})
        self.assertTrue(s["is_low"])
        c = self.app(self.admin, "post", "/categories/", {"name": "Jouets"}, 201)
        self.assertFalse(self.app(self.admin, "post", f"/categories/{c['id']}/toggle/")["is_active"])
        self.app(self.don, "post", "/categories/", {"name": "X"}, 403)
        don = self.don_mobile()
        r = self.app(self.don, "post", "/reports/", {"kind": "donation", "object_id": don["id"], "reason": "Souci"}, 201)
        self.app(self.admin, "post", f"/reports/{r['id']}/resolve/")
        self.assertEqual(self.app(self.admin, "get", "/reports/?status=OPEN")["count"], 0)


class CorsTests(TestCase):
    @override_settings(CORS_ORIGINS=["http://localhost:8081"])
    def test_origines(self):
        options = {"HTTP_ACCESS_CONTROL_REQUEST_METHOD": "POST"}
        r = self.client.options("/api/mobile/auth/login/", HTTP_ORIGIN="http://localhost:8081", **options)
        self.assertEqual((r.status_code, r["Access-Control-Allow-Origin"]), (204, "http://localhost:8081"))
        r = self.client.options("/api/mobile/auth/login/", HTTP_ORIGIN="http://pirate.example", **options)
        self.assertNotIn("Access-Control-Allow-Origin", r)
        r = self.client.get("/connexion/", HTTP_ORIGIN="http://localhost:8081")
        self.assertNotIn("Access-Control-Allow-Origin", r)
