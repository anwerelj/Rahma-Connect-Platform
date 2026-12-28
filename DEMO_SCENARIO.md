# Rahma Connect: demo scenario

A step-by-step script to **run the project and see everything we built**. It follows **one real story**: Amel, a student, asks for a laptop and receives it. Around that story, short parts show the rest.

- **Duration:** about 35 min, plus 10 min of preparation.
- **How to read it:** do the numbered steps in order. The text after → is what you should see.
- **In a hurry?** Do Part 0, then Part 4. That is the heart of the project.

## What's new since the last scenario

Last time you saw accounts (BF1), donations (BF2), help requests (BF3) and the first API. Since then:

| New | What it does | See it in |
|---|---|---|
| **French / Arabic** (BF12) | The whole site in both languages, right to left in Arabic | Part 2 |
| **Location** (BF9) | "Utiliser ma position" button, distances in km | Part 3 |
| **Map** (BF9) | Donations and missions on a map | Parts 3 and 4 |
| **QR code** (BF11) | Confirm collection and delivery with the donation's code | Parts 3, 4 and 5 |
| **Matching score** (AI) | Each donation gets a score out of 100, with the reasons | Part 4 |
| **Deliveries** (BF6) | Missions for the driver, closest first, with the distance | Part 4 |
| **Notifications** (BF7) | The 🔔 bell updates by itself | Part 4 |
| **Association needs** (BF4) | Declare a need and reserve donations for it | Part 5 |
| **Stock** (BF5) | Quantities update automatically, low-stock alerts | Part 5 |
| **Admin** (BF8) | Block accounts, verify associations, handle reports, follow deliveries and stock | Part 6 |
| **Dashboards and impact** (BF10, BF13) | Charts for each role, social impact page with estimated meals saved | Part 6 |
| **Forecast** (AI) | Expected requests next month | Part 6 |
| **Mobile API** | Now covers all of the above | Part 7 |
| **Automated tests** | 96 before, **276** now | Part 8 |

---

## Part 0: Preparation (before the meeting, ~10 min)

You need **Python 3.12 or newer**, **Git**, **PostgreSQL** (installed and running), and an Internet connection during the demo (for the map). Run the commands one at a time in PowerShell.

### 0.1 Get the latest version

**If you already have the project**, open PowerShell in the `Rahma-Connect-Platform` folder:

```powershell
git checkout main
```

```powershell
git pull
```

**If you don't have it yet:**

```powershell
git clone https://github.com/anwerelj/Rahma-Connect-Platform.git
```

```powershell
cd Rahma-Connect-Platform
```

### 0.2 Install

Only if there is no `venv` folder yet:

```powershell
python -m venv venv
```

Then, for everyone (new libraries were added since last time, so **don't skip the second command**):

```powershell
venv\Scripts\activate
```

```powershell
pip install -r requirements.txt
```

```powershell
cd rahma_connect
```

### 0.3 Prepare the database

**First time only.** Create the PostgreSQL database. It asks for the password you chose when you installed PostgreSQL (replace `18` with your version if needed):

```powershell
& "C:\Program Files\PostgreSQL\18\bin\createdb.exe" -U postgres -T template0 -E UTF8 rahma_connect
```

Create your settings file, unless you already have a `.env`:

```powershell
Copy-Item .env.example .env
```

Open it and write that same password after `POSTGRES_PASSWORD=`, then save. This file is never sent to GitHub.

```powershell
notepad .env
```

**Every time.** Update the tables:

```powershell
python manage.py migrate
```

If the database already has data, empty it. **This erases everything in it**, and asks you to type `yes`:

```powershell
python manage.py flush
```

Then create the demo data:

```powershell
python manage.py seed --demo
```

```powershell
python manage.py seed --admin-email admin@rahma.tn
```

The last command asks you to choose an admin password. Nothing shows while you type; that's normal. The second one prints a lot of text: those are the emails the site would send.

### 0.4 Start the site

```powershell
python manage.py runserver
```

It should print `Base de donnees : PostgreSQL`. If it says SQLite, check your `.env` file.

Leave this window open and go to **http://127.0.0.1:8000**.

**Tip:** use one normal window and one private window, so you can be logged in as two people at once.

### Demo accounts

Same password for all of them except the admin: **`RahmaDemo2026!`**

| Email | Who | Role |
|---|---|---|
| `beneficiaire@demo.tn` | Amel Trabelsi, student | Beneficiary |
| `association@demo.tn` | Association Rahma Tunis (**verified**) | Association |
| `association2@demo.tn` | Croissant Solidaire Sfax (**not verified**) | Association |
| `donateur@demo.tn` | Restaurant El Medina | Donor |
| `donateur2@demo.tn` | Sami Ben Ali, owns the laptop | Donor |
| `livreur@demo.tn` | Karim Transport | Driver |
| `admin@rahma.tn` | Administrator (the password you chose) | Admin |

---

## Part 1: Intro (1 min, nothing to click)

> "Rahma Connect links donors, associations, beneficiaries and drivers. The website and the mobile app use the same rules, written in one place, so they always behave the same way."

---

## Part 2: Accounts and languages, BF1 + BF12 (4 min)

**2.1 Sign-up**
1. Click **Nous rejoindre** and choose the role **Association** → extra fields appear, such as the registration number.
2. Switch to **Donateur**, fill in the form and try the password `12345678` → it is refused as too weak.
3. Use a strong password → you land on the donor dashboard. Log out.

**2.2 Forgotten password**
1. On the login page, click **Mot de passe oublié** and enter `donateur@demo.tn`.
2. Look at the PowerShell window → the email with the reset link is there, on one line.
3. Open the link with `Ctrl` + click, or copy it into the browser → the new password form opens. **Don't save a new password**: this account is used again in Part 3.

> "The page answers the same thing for an unknown email, so nobody can find out who is registered."

**2.3 Arabic** 🆕
1. Click **العربية** at the top → the whole page switches to Arabic, from right to left.
2. Click **Français** to go back. Do this now, so the button names below match your screen.

---

## Part 3: Donations, QR code and map, BF2 + BF9 + BF11 (5 min)

Log in as **`donateur@demo.tn`**.

1. Click **Publier un don** and fill in the form: "Pain du jour", Alimentation, quantity 30, and a photo.
2. Type "Tunis" as the location. You can also click **📍 Utiliser ma position** to save the exact GPS point → distances use it.
3. Publish it and open it from **Mes dons** → it has its own reference (`RAHMA-DON-2026-…`), a **QR code** with the reference printed underneath, and a history.
4. Click **Modifier** and change the quantity → saved.

> "The donor prints the QR code and sticks it on the parcel. A donation can be edited only until an association reserves it."

**Security check:** log in as **`association2@demo.tn`**, open **Dons disponibles** and click **Réserver** on a donation → refused: *"Votre association doit être vérifiée par un administrateur pour réserver des dons."*

**The map** 🆕
1. Log in as **`association@demo.tn`** and open **Dons disponibles** → a map shows the donations and the association's own position.
2. Click the pin marked **3**, in Ariana → the three donations there, each with its distance and a link.

> "In this list, positions are rounded to about 100 metres, so a donor's exact address isn't shown on the map."

---

## Part 4: The full story ⭐ (9 min)

> "Amel needs a laptop to study. We follow her request to the end, through four different people."

**Step 1. Amel asks** (`beneficiaire@demo.tn`)
1. Open **Mes demandes** → *"Ordinateur pour mes études"* is already there, waiting for approval.

**Step 2. The association approves** (`association@demo.tn`, private window)
1. Open **Demandes à valider** → the most urgent requests come first.
2. Click **Valider** on the laptop request.

**Step 3. The AI suggests a donation** 🆕
1. On that request, click **Trouver un don** → *"Ordinateur portable Dell"* appears with a **score out of 100** (about 83).
2. Click **Pourquoi ce score ?** → the five criteria: compatibility, urgency, distance, quantity, and age or use-by date.
3. Click **Réserver pour cette demande**.

> "The score helps, but the association always decides."

**Step 4. The donor accepts** (`donateur2@demo.tn`)
1. Look at the 🔔 bell → a notification about the reservation.
2. Open **Réservations** and click **Accepter**.
3. Back on Amel's side, refresh → her request is now **Don trouvé**, by itself.

**Step 5. The driver collects it, with the QR code** 🆕
1. As `association@demo.tn`, open **Collecte et distribution** and click **Créer une mission** on the laptop.
2. As `livreur@demo.tn`, open **Missions** → the map shows the route, and the mission says *"Collecte à 13,5 km de vous"*. Open it.
3. Click **Accepter la mission**, then **Je pars vers le point de collecte**.
4. **Copy the reference** shown under the title (`RAHMA-DON-2026-0003`). You need it here and in step 6.
5. Click **Scanner un QR code**, paste the reference and click **Confirmer** → *"Collecte confirmée."*
6. On the mission, click **Démarrer la livraison**.

> "Free missions are sorted by distance, closest first. Once a driver accepts one, the other drivers can't open it any more."

> "On a phone, the driver scans the parcel. If the camera can't read it, they type the reference, as we just did."

**Step 6. Amel confirms, with the same code** 🆕
1. As Amel, open her request → **Livraison en cours**.
2. Click **Scanner un QR code**, enter the same reference and confirm → *"Livraison confirmée."*
3. Look at the history at the bottom → every step, with who did it and when.

> "One code, two confirmations. The driver's mission was closed at the same time."

**Optional:** as the association, click **Refuser** on *"Vêtements chauds pour mes enfants"* → a reason is required, and Amel can read it.

---

## Part 5: Needs and stock, BF4 + BF5 (5 min) 🆕

Here the donor hands the donation over directly, without a driver.

**5.1 Cover a need**
1. As `association@demo.tn`, open **Besoins** → *"Colis alimentaires pour 15 familles"*, **0 / 15** received.
2. Click **Trouver un don**, choose *"Colis de produits secs"* and click **Réserver pour ce besoin**.
3. As `donateur@demo.tn`, open **Réservations** and click **Accepter**.
4. Open that donation and click **Confirmer la remise du don**. **Copy its reference** (`RAHMA-DON-2026-0002`).
5. As the association, open **Scanner un QR code**, enter the reference and confirm → *"Livraison confirmée."*
6. Open **Besoins** again → **10 / 15**.

**5.2 See the stock follow**
1. Open **Stock** → *"Alimentation (dons reçus)"* went up by 10, without typing anything.
2. *"Colis alimentaires"* is marked **Stock faible**, because it is under its minimum.
3. On *"Couvertures"*, choose **Sortie**, enter 20 and click **Appliquer** → it becomes **Stock faible** and a notification arrives.

> "When a stock gets low, the related needs become more urgent automatically."

---

## Part 6: Admin, dashboards and forecast, BF8 + BF10 + BF13 (4 min) 🆕

**6.1 Report a problem**
1. As Amel, open a request, click **Signaler un problème** and send a short message.

**6.2 The admin** (`admin@rahma.tn`)
1. Open **Signalements** → Amel's report is there. Click **Marquer traité**.
2. Open **Associations** and click **Vérifier** on *Croissant Solidaire Sfax* → it can now reserve donations.
3. Open **Utilisateurs** → each account has a **Bloquer** button, and **Changer le rôle** if it has no activity yet.
4. Open **Tableau de bord** → figures, charts and **Prévision des besoins** for next month.
5. Open **Livraisons** → every delivery, those without a driver, and those with no news for 48 hours (adjustable). **Stocks** → the stock of every association, low stock first.
6. Open **Paramètres** → change the weights of the matching score (total 100) and the follow-up delay. The ranking of recommended donations changes at once. **Rétablir les valeurs par défaut** undoes it.
7. Open **Impact** → people helped, donations redistributed, deliveries made, and **Repas sauvés (estimation)**: **12**.

> "Meals saved is an estimate: one distributed food item counts as one meal. The page explains how each figure is calculated."

> "The forecast is marked *Données de démonstration*, because it needs at least three full months of real requests."

---

## Part 7: The mobile side, the API (3 min)

> "Everything we clicked is available to the mobile app, with the same rules."

Open a **second PowerShell window** and keep the first one running. Do Part 4 first, because these commands use its result.

**Log in**
```powershell
$r = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/auth/login/ -ContentType "application/json" -Body '{"email":"association@demo.tn","password":"RahmaDemo2026!"}'
```

```powershell
$h = @{ Authorization = "Bearer $($r.access)" }
```

```powershell
$r.user
```

**Available donations, closest first**
```powershell
(Invoke-RestMethod "http://127.0.0.1:8000/api/dons/?tri=distance" -Headers $h).results | Select-Object ref, titre, distance_km
```

**Finished requests** → Amel's laptop is in the list
```powershell
(Invoke-RestMethod "http://127.0.0.1:8000/api/demandes/?statut=RECU" -Headers $h).results | Select-Object id, titre, statut
```

**Scan the laptop again** 🆕 → refused with **400**, because it was already delivered
```powershell
try { Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/scan/ -Headers $h -ContentType "application/json" -Body '{"code":"RAHMA-DON-2026-0003"}' } catch { $_.Exception.Response.StatusCode.value__ }
```

**Password guessing is blocked** → the last attempts answer **429**. Do this one last: API logins are then blocked for about a minute.
```powershell
1..11 | ForEach-Object { try { Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/auth/login/ -ContentType "application/json" -Body '{"email":"x@x.tn","password":"bad"}' } catch { $_.Exception.Response.StatusCode.value__ } }
```

**For the mobile team:** every address is listed in the **README**. To connect the QR scanner, send the scanned text as it is to `POST /api/scan/`.

---

## Part 8: The automated tests (2 min)

The tests check all the rules by themselves. They use their own temporary database, so your data is safe.

In the second window, from the `Rahma-Connect-Platform` folder:

```powershell
venv\Scripts\activate
```

```powershell
cd rahma_connect
```

```powershell
python manage.py test core mobile_api
```

→ After a few seconds: **`Ran 276 tests`**, then **`OK`**.

**To test one subject only**, add its name. For example, for the QR code:

```powershell
python manage.py test core.tests.QrScanTests
```

| Subject | Name to use | Tests |
|---|---|---|
| Accounts | `core.tests.AccountTests` | 14 |
| Donations | `core.tests.DonationBF2Tests` | 11 |
| Help requests | `core.tests.HelpRequestBF3Tests` | 16 |
| Needs | `core.tests.NeedTests` | 12 |
| Stock | `core.tests.StockSyncTests` | 3 |
| Deliveries (API) | `core.tests.ApiReservationMissionTests` | 6 |
| QR code | `core.tests.QrScanTests` | 12 |
| Location | `core.tests.GeolocationFormTests` | 10 |
| Map | `core.tests.MapTests` | 4 |
| Nearest driver | `core.tests.NearestDriverTests` | 4 |
| Matching score | `core.tests.MatchingScoreTests` | 12 |
| Forecast | `core.tests.ForecastTests` | 9 |
| Dashboards and impact | `core.tests.DashboardImpactTests` | 8 |
| French / Arabic | `core.tests.LanguageTests` | 22 |

The table shows the main groups; the full command runs all 276.

---

## Part 9: Wrap-up (1 min)

**Done:** the main flow of all 13 BFs on the web, the API for the mobile app, the matching score, the map, the forecast, French and Arabic, and 276 tests.

**Next:**
- Mobile app: test it on real phones (camera, GPS)

---

## After the demo

**To start the demo again:** stop the server with `Ctrl+C`, then redo 0.3 from `flush` and 0.4.

**If PostgreSQL stops working just before the demo:** leave `POSTGRES_DB=` empty in `.env`, then redo 0.3 from `migrate` and 0.4. The site then uses a separate SQLite file.

## If something goes wrong

| Problem | Fix |
|---|---|
| `activate` is refused ("running scripts is disabled") | Run `Set-ExecutionPolicy -Scope Process Bypass`, then try again. It only affects this window. |
| `No module named ...` | The venv isn't active, or `pip install -r requirements.txt` was skipped |
| `no such table`, or `relation ... does not exist` | Run `python manage.py migrate` |
| `password authentication failed` or `no password supplied` | Check `POSTGRES_PASSWORD` in `.env` |
| `database "rahma_connect" does not exist` | Create it: first command of 0.3 |
| `has no equivalent in encoding "WIN1252"` | The database isn't in UTF-8: delete it in pgAdmin, then create it again with the first command of 0.3 |
| `connection refused` | PostgreSQL isn't running: start its service in the Windows **Services** app |
| The site is in Arabic | Click **Français** at the top |
| "Aucun don à confirmer ne correspond à ce code" | Wrong reference, or you are logged in as someone who isn't part of this donation |
| "Indiquez d'abord votre départ vers le point de collecte" | The driver must click **Je pars vers le point de collecte** first |
| "Carte indisponible" instead of the map | No Internet connection. Everything else still works. |
| The reset link sends you to the dashboard | You are still logged in: log out, then open the link again |
| No camera button on the scan page | Normal on most computers: type the reference |
| The laptop isn't in **Trouver un don** | It's already reserved: start the demo again |
| Accents look strange in PowerShell (`Ã©tudes`) | Only a display problem in PowerShell. The data is correct. |
| Too many login attempts | Wait 5 minutes, or restart the server |
| Port 8000 already in use | Run `python manage.py runserver 8001` and open http://127.0.0.1:8001 |
