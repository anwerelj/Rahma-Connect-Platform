# Rahma Connect Platform

Plateforme de solidarité et de redistribution des ressources (donateurs, associations, bénéficiaires, partenaires logistiques, administrateur).

- **Web** : Django + templates (dossier `rahma_connect/core/templates`)
- **API REST** : Django REST Framework + JWT (`/api/`)
- **API de l'application mobile** : `rahma_connect/mobile_api/` (`/api/mobile/`), écrite par l'équipe mobile
- **Logique métier** : `rahma_connect/core/services/` — partagée par le web et l'API. Une vue (web ou API) ne modifie jamais un statut directement : elle appelle un service.

## Installation

Il faut Python 3.12 ou plus récent et **PostgreSQL** installé et démarré.

1. Créer la base (une seule fois ; le mot de passe PostgreSQL est demandé ; adapter `18` à la version installée) :

```powershell
& "C:\Program Files\PostgreSQL\18\bin\createdb.exe" -U postgres -T template0 -E UTF8 rahma_connect
```

2. Installer le projet et préparer la configuration :

```powershell
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
cd rahma_connect
copy .env.example .env
```

3. Ouvrir `.env` et renseigner `POSTGRES_PASSWORD` (Mailtrap et `SECRET_KEY` si besoin), puis :

```powershell
python manage.py migrate
python manage.py seed --demo                       # catégories + comptes/données de démo
python manage.py seed --admin-email admin@rahma.tn # compte administrateur (mot de passe demandé)
python manage.py runserver
```

Comptes de démonstration (développement uniquement) : voir `DEMO_USERS` et `DEMO_PASSWORD` dans
`rahma_connect/core/management/commands/seed.py`.

Sans identifiants Mailtrap dans `.env`, les e-mails sont affichés dans la console du serveur.

Tests : `python manage.py test core mobile_api`

## Architecture

- `config/` configure Django, les routes globales et la base de données.
- `core/models.py` définit les données persistantes.
- `core/services/` contient les règles métier communes au web et à l'API.
- `core/views/` expose les pages web ; `core/api/` expose l'API REST JWT.
- `mobile_api/` expose l'API de l'application mobile (sans modèle ni table : elle appelle les services de `core`).
- `core/templates/` et `core/static/` contiennent l'interface web.
- `core/management/commands/` fournit les commandes de données initiales et de traduction.

Une requête web ou API passe par une vue, puis appelle un service métier. Les services
accèdent aux modèles et appliquent les règles de statut, droits et validations. Ainsi,
la logique reste cohérente entre l'interface web et l'application mobile.

### Base de données PostgreSQL

Le projet utilise PostgreSQL. Chaque membre de l'équipe a sa propre base locale, avec les mêmes données de démo.
La connexion se règle dans `rahma_connect/.env`, qui n'est jamais versionné (modèle : `.env.example`).
Au démarrage, le serveur affiche la base utilisée.

- **Créer la base sans la ligne de commande** : dans pgAdmin, exécuter
  `CREATE DATABASE rahma_connect ENCODING 'UTF8' TEMPLATE template0;`. L'UTF-8 est indispensable pour l'arabe.
- **Repartir de zéro** : `python manage.py flush` (efface toutes les données), puis relancer les commandes `seed`.
- **Secours sans PostgreSQL** : laisser `POSTGRES_DB` vide dans `.env`. Le projet utilise alors le fichier
  `db.sqlite3`. Les données des deux bases sont séparées.

Découvrir le projet pas à pas : [DEMO_SCENARIO.md](DEMO_SCENARIO.md) (installation, scénario complet, tests).

Interface technique Django (développeurs, compte administrateur) : `/django-admin/`

## Langues : français et arabe (BF12)

Le bouton « العربية / Français » change la langue (cookie d'un an) ; sans choix, celle du navigateur est utilisée,
et le français par défaut. En arabe, la page passe de droite à gauche (`dir="rtl"`).

Toutes les pages sont traduites. Les notifications et les e-mails sont écrits dans la langue du destinataire
(`Utilisateur.langue`, enregistrée à l'inscription, à la connexion et par le bouton de langue ; français si elle est vide).
L'app mobile peut la changer : `PATCH /api/auth/me/` avec `{"langue": "ar"}` (ou `"fr"`).

Ajouter un texte traduit (le texte français sert d'identifiant) :

1. Le marquer : `{% translate "Texte" %}` dans un template (avec `{% load i18n %}`), `_("Texte")` en Python ;
   pour `app.js`, `t("Texte")` et l'ajouter à `TEXTES_JS` (`core/context_processors.py`).
2. Ajouter `msgid` / `msgstr` dans `core/locale/ar/LC_MESSAGES/django.po`.
3. Lancer `python manage.py traductions` (liste les textes manquants et compile le `.mo`, sans GNU gettext),
   redémarrer le serveur, puis versionner le `.po` **et** le `.mo`.

Un test échoue si un texte marqué n'est pas traduit ou si le `.mo` n'est pas à jour.
En CSS, utiliser `margin-inline-start`, `inset-inline-end`, etc. plutôt que `left` / `right`.

## Carte (BF9)

Les pages « Dons disponibles », « Missions » et le détail d'une mission affichent une carte (Leaflet + OpenStreetMap,
connexion Internet nécessaire ; sinon un message la remplace). Données : `core/services/carte.py`, affichage :
`core/static/core/js/carte.js`. Dans les listes, les positions sont arrondies à environ 100 m ; le livreur voit le
point de collecte exact une fois la mission acceptée. Les trajets sont tracés à vol d'oiseau.

## Application mobile (Expo)

L'application est dans le dépôt de l'équipe mobile : [aouididitasnim/rahma-connect](https://github.com/aouididitasnim/rahma-connect),
dossier `mobile`. Elle appelle `/api/mobile/` sur ce serveur : même base et mêmes comptes que le site.
La copie du serveur (dossier `backend`) de ce dépôt n'est pas nécessaire.

1. Démarrer ce serveur : `python manage.py runserver` (pour un téléphone : `runserver 0.0.0.0:8000`, même Wi-Fi que le PC).
2. Dans le dossier `mobile` : `npm install` (une seule fois), puis `npx expo start`, et `w` pour l'ouvrir dans le navigateur.

Avec `DEBUG=True`, tout navigateur peut appeler l'API ; sinon, renseigner `CORS_ORIGINS` dans `.env`.

## API REST (application mobile)

Équipe mobile : commencer par [MOBILE_API_GUIDE.md](MOBILE_API_GUIDE.md) (connexion au serveur, jetons, exemples, parcours complet).

Authentification par JWT : envoyer `Authorization: Bearer <access>` sur chaque requête.
Le jeton d'accès dure 30 min, le refresh 7 jours (rotation activée : chaque refresh renvoie un nouveau refresh token).

| Méthode | URL | Corps | Réponse |
|---|---|---|---|
| POST | `/api/auth/login/` | `{email, password}` | `{access, refresh, user}` |
| POST | `/api/auth/refresh/` | `{refresh}` | `{access, refresh}` |
| POST | `/api/auth/verify/` | `{token}` | 200 si valide |
| POST | `/api/auth/logout/` | `{refresh}` | 205 (refresh révoqué) |
| POST | `/api/auth/register/` | `{nom, email, password, role, telephone?, ville?, latitude?, longitude?, langue?, profil?}` | 201 `{access, refresh, user}` |
| GET / PATCH | `/api/auth/me/` | champs du compte + `profil` (champs du rôle) | compte + `profil` du rôle |
| POST | `/api/auth/password/change/` | `{old_password, new_password}` | nouveaux `{access, refresh}` (anciens révoqués) |
| POST | `/api/auth/password/reset/` | `{email}` | 200 (ne révèle pas si le compte existe) |
| POST | `/api/auth/password/reset/confirm/` | `{uid, token, new_password}` | 200 (lien à usage unique) |
| GET | `/api/categories/` | — | catégories actives (public) |
| GET | `/api/tableau-de-bord/` | — | `{indicateurs, graphiques, impact?, previsions?}` du rôle connecté (mêmes chiffres que le web) |
| GET | `/api/impact/` | — | impact de la plateforme : `beneficiaires_aides`, `dons_redistribues`, `unites_distribuees`, `repas_sauves` (estimation : 1 article alimentaire = 1 repas), `livraisons`, `par_categorie`, + `indicateurs`, `graphique` |
| GET | `/api/dons/` | `?q=`, `?categorie=<id>`, `?tri=recent\|distance` | dons disponibles non expirés (associations) |
| POST | `/api/dons/` | multipart : `titre, categorie, description, quantite, etat, localisation, date_limite?, latitude?, longitude?, photo?` | 201, don créé (donateurs) |
| GET | `/api/dons/<id>/` | — | détail + `historique` (un donateur ne voit que ses dons) |
| PATCH | `/api/dons/<id>/` | champs partiels, `photo`, `supprimer_photo` | don modifié (tant qu'il est disponible) |
| POST | `/api/dons/<id>/statut/` | `{statut}` : `RESERVE`, `COLLECTE`, `RECU`, `DISTRIBUE`, `ANNULE` | don mis à jour (mêmes règles que le web) |
| GET | `/api/mes-dons/` | `?statut=` | dons du donateur connecté |
| GET | `/api/demandes/` | `?statut=` | bénéficiaire : ses demandes ; association vérifiée : en attente (les plus urgentes d'abord) + celles qu'elle suit |
| POST | `/api/demandes/` | `{titre, categorie, description, quantite, motif, priorite, localisation, latitude?, longitude?}` | 201, demande en attente (bénéficiaires) |
| GET | `/api/demandes/<id>/` | — | détail + `historique` + `don` réservé |
| PATCH | `/api/demandes/<id>/` | champs partiels | demande modifiée (tant qu'elle est en attente) |
| POST | `/api/demandes/<id>/statut/` | `{statut, motif_refus?}` : `VALIDE`, `REFUSE` (motif obligatoire), `ANNULEE`, `RECU` | demande mise à jour |
| GET | `/api/demandes/<id>/dons-compatibles/` | — | dons disponibles de la même catégorie, du meilleur `score` (sur 100) au moins bon, avec `criteres` |
| POST | `/api/demandes/<id>/reserver/` | `{don}` | 201, réservation liée à la demande |
| GET | `/api/beneficiaires/` | `?q=` (nom, ville, téléphone) | personnes dont l'association a accepté une demande : coordonnées, `nb_demandes`, `nb_en_cours`, `nb_recues`, `derniere_demande` |
| GET | `/api/beneficiaires/<id>/` | — | fiche + `demandes` traitées par l'association (404 si elle ne suit pas cette personne) |
| GET | `/api/besoins/` | `?statut=ACTIF\|SATISFAIT\|ANNULE` | besoins de l'association connectée, actifs et prioritaires d'abord |
| POST | `/api/besoins/` | `{description, categorie, quantite, priorite?, localisation}` | 201, besoin déclaré (associations) |
| GET | `/api/besoins/<id>/` | — | détail + `reservations` liées |
| PATCH | `/api/besoins/<id>/` | champs partiels | besoin modifié (tant qu'il est actif) |
| POST | `/api/besoins/<id>/statut/` | `{statut}` : `SATISFAIT`, `ANNULE`, `ACTIF` (rouvrir) | besoin mis à jour |
| GET | `/api/besoins/<id>/dons-compatibles/` | — | dons disponibles de la catégorie, avec `score` et `criteres` |
| POST | `/api/besoins/<id>/reserver/` | `{don}` | 201, réservation liée au besoin (association vérifiée) |
| GET | `/api/reservations/` | `?statut=EN_ATTENTE\|CONFIRMEE\|REFUSEE\|ANNULEE` | donateur : réservations faites sur ses dons ; association : les siennes |
| GET | `/api/reservations/<id>/` | — | détail (`don`, `donateur`, `association`, `demande`, `besoin`) + `historique` |
| POST | `/api/reservations/<id>/reponse/` | `{statut}` : `CONFIRMEE`, `REFUSEE` | réservation mise à jour (donateur du don, une seule réponse) |
| GET | `/api/missions/` | livreur : `?onglet=dispo\|mes\|terminees` (défaut `dispo`) ; association : `?statut=` | missions visibles ; `distance_livreur_km` : du livreur (position du profil) au point de collecte, null si inconnue ou don déjà récupéré ; `dispo` est trié du plus proche au plus loin |
| POST | `/api/missions/` | `{don}` | 201, mission créée (association, réservation confirmée, une mission par don) |
| GET | `/api/missions/<id>/` | — | détail + `historique` + `etape_suivante` `{statut, libelle}` (null une fois livrée) |
| POST | `/api/missions/<id>/avancer/` | `{statut}` : étape suivante uniquement | mission mise à jour ; `ACCEPTE` assigne la mission au livreur connecté |
| GET | `/api/notifications/` | `?unread=1` | notifications de l'utilisateur connecté |
| POST | `/api/notifications/<id>/lue/` | — | notification marquée comme lue |
| POST | `/api/notifications/lire-toutes/` | — | `{updated}` |
| GET | `/api/dons/<id>/qr/` | — | QR code SVG du don (référence + lien) ; mêmes droits que la fiche du don |
| POST | `/api/scan/` | `{code}` : contenu du QR code scanné, ou référence saisie à la main | `{operation, message, don, mission, demande}` ; confirme la collecte (livreur) ou la livraison (association, bénéficiaire) |
| GET | `/api/stock/` | — | articles du stock de l'association connectée |
| POST | `/api/stock/` | `{nom, categorie, quantite_actuelle?, stock_min?, stock_max?}` | 201, article créé (associations) |
| GET / PATCH | `/api/stock/<id>/` | `{stock_min?, stock_max?}` | article (seuils d'alerte modifiés) |
| POST | `/api/stock/<id>/mouvement/` | `{type, quantite}` : `ENTREE`, `SORTIE`, `AJUSTEMENT` (= nouvelle quantité exacte) | 201, article mis à jour |
| GET | `/api/stock/mouvements/` | `?stock=<id>` | historique des mouvements (plus récents d'abord) |
| GET | `/api/signalements/` | `?statut=OUVERT\|EN_COURS\|TRAITE` | mes signalements (administrateur : tous) |
| POST | `/api/signalements/` | `{motif, description?, don?, demande?}` | 201, signalement transmis aux administrateurs |
| POST | `/api/signalements/<id>/traiter/` | `{statut}` : `EN_COURS`, `TRAITE` | signalement mis à jour (administrateur) |
| POST | `/api/admin/utilisateurs/<id>/statut/` | — | `{id, is_active}` : bloque / débloque le compte (administrateur) |
| POST | `/api/admin/utilisateurs/<id>/role/` | `{role}` : `donateur`, `association`, `beneficiaire`, `logistique` | `{id, role}` (administrateur ; 400 si le compte a déjà une activité) |
| POST | `/api/admin/categories/` | `{nom, description?}` | 201, catégorie créée (administrateur) |
| POST | `/api/admin/categories/<id>/statut/` | — | catégorie activée / désactivée (administrateur) |
| POST | `/api/admin/associations/<id>/verification/` | `{statut}` : `VERIFIEE`, `REFUSEE` (`id` du profil association) | `{id, statut_verification}` (administrateur) |

Suivi d'une demande : `EN_ATTENTE` → `VALIDE` (ou `REFUSE` avec motif, ou `ANNULEE` par le bénéficiaire)
→ `DON_TROUVE` (le donateur accepte la réservation liée) → `EN_LIVRAISON` (livraison démarrée ou don distribué)
→ `RECU` (confirmé par le bénéficiaire). Les étapes `DON_TROUVE` et `EN_LIVRAISON` sont automatiques.

Réservation (BF4) : `EN_ATTENTE` → `CONFIRMEE` ou `REFUSEE` (réponse du donateur ; un refus remet le don `DISPONIBLE`).

Besoin (BF4) : `quantite_reservee` (dons réservés, reçus compris), `quantite_recue`, `quantite_restante` (à trouver).
Il passe à `SATISFAIT` automatiquement quand la quantité reçue suffit. Un don est toujours réservé en entier :
le surplus reste dans le stock de l'association.

Mission (BF6) : `CREE` → `ACCEPTE` → `EN_ROUTE` → `RECUPERE` (don `COLLECTE`) → `EN_LIVRAISON` → `LIVRE` (don `RECU`).
Un livreur voit les missions libres et les siennes, jamais celles assignées à un autre livreur.

Scan (BF11) : l'app envoie tel quel le texte du QR code (`référence | lien`), ou la référence saisie. Le livreur scanne à la
collecte (mission `EN_ROUTE` → `RECUPERE`) ; l'association ou le bénéficiaire scanne à la livraison (mission `EN_LIVRAISON` →
`LIVRE`, don `RECU` ; pour le bénéficiaire, demande `RECU`). `operation` = `COLLECTE` ou `LIVRAISON`. Erreurs : 400 mauvaise
étape ou déjà confirmé, 403 rôle non concerné, 404 code inconnu ou don d'un autre. Sur le web : page `/scanner/` (la caméra
demande HTTPS et un navigateur avec lecteur de QR codes intégré ; sinon, saisie de la référence).

Tableaux de bord (BF10) : `indicateurs` = `[{cle, label, value}]` ; `graphiques` = `[{cle, titre, type, items, total, vide}]`
avec `type` = `barres` ou `colonnes` et `items` = `[{label, value, pct, alerte}]` (`pct` : longueur de la barre en %,
`alerte` : stock faible). Si `total` vaut 0, afficher le message `vide`.

Matching par score (§8.2) : `criteres` = `[{cle, label, poids, points, pct, explication}]` ; `score` = somme des `points`.
Poids par défaut : compatibilité 35, urgence 25, distance (don ↔ association) 20, quantité 10, ancienneté de la demande ou date
limite proche du don 10. L'urgence et l'ancienneté sont celles de la demande, donc communes à tous les dons proposés.
L'administrateur règle les poids dans la page « Paramètres » (total 100) ; `poids` peut donc changer, et valoir 0. Le score est une proposition : l'association choisit toujours.

Prévision des besoins (§8.3) : `previsions` (association et administrateur) =
`{mois, disponible, demo, nb_mois, erreur_moyenne, categories, graphique}` avec
`categories` = `[{nom, historique, prevu, unites_prevues, tendance, erreur_moyenne}]` (`tendance` : `hausse`, `baisse`, `stable`).
Régression linéaire simple par catégorie sur les 6 derniers mois complets au maximum (3 au minimum) ; `erreur_moyenne` est la MAE
mesurée sur les mois passés. Dans `graphique`, l'élément `prevision: true` est la valeur prévue. Si `disponible` est faux,
l'historique est trop court. Si `demo` est vrai, les chiffres sont fictifs : il faut l'indiquer à l'écran
(réglage `PREVISIONS_DEMO`, actif par défaut seulement avec `DEBUG=True`).

Stock (BF5) : quand une association confirme la réception d'un don (ou qu'une mission le livre), il entre dans
l'article « <Catégorie> (dons reçus) » de son stock ; quand elle le distribue, il en sort. Ces articles ne sont jamais
mélangés avec ceux gérés à la main. Un don réservé pour la demande d'un bénéficiaire n'entre pas dans le stock :
il est destiné à ce bénéficiaire. Sous le seuil minimum, l'association reçoit une alerte « Stock faible ».

Photos des dons : JPEG, PNG ou WEBP, 5 Mo max. Elles sont redimensionnées (1600 px) et ré-encodées en JPEG,
ce qui supprime les métadonnées EXIF (dont la position GPS). En production, servir `/media/` par le serveur web.

Le jeton d'accès contient aussi `role` et `nom` (claims JWT). Un compte bloqué (`is_active = False`) ne peut plus obtenir de jeton.

## Modèle de données (résumé)

- `Utilisateur` (connexion par e-mail, champ `role`) + `ProfilDonateur`, `ProfilAssociation` (vérification par l'admin), `ProfilBeneficiaire`
- `Categorie`, `Don` (référence `RAHMA-DON-AAAA-NNNN`), `DemandeAide`, `Besoin`, `Reservation` (une seule active par don), `Stock` + `MouvementStock`, `Mission`
- Support : `HistoriqueStatut` (traçabilité de chaque changement de statut), `Notification`, `Signalement`
