# Rahma Connect: API guide for the mobile team

> The Expo app uses its own addresses, under `/api/mobile/` (code: `rahma_connect/mobile_api/`). This guide describes the general API, `/api/`. Both follow the same rules and use the same database.

The mobile app uses the **same backend and the same database as the website**, through this API. A donation published on the phone appears on the website at once, and the reverse.

```
Website ─────┐
             ├──► Django backend ──► one database
Mobile app ──┘    (API: /api/)
```

- The app **never connects to the database**. It only calls the API.
- All the rules (who can reserve, stock, notifications, history) are applied by the backend. The app shows what the API returns and displays the errors.
- This guide explains how to connect. The full list of addresses is in the [README](README.md#api-rest-application-mobile).

---

## 1. Connect to the server

### The shared server (everyone sees the same data)

One computer runs the backend, and the phones use the same Wi-Fi. On that computer, in the `rahma_connect` folder:

```powershell
python manage.py runserver 0.0.0.0:8000
```

If Windows asks, allow Python on **private networks**. To find the computer's address, look for "IPv4 Address" (for example `192.168.1.20`):

```powershell
ipconfig
```

To check from the phone, open `http://192.168.1.20:8000/api/categories/` in its browser. You should see the list of categories.

### Which base address to use

| Where the app runs | Base address |
|---|---|
| Real phone, same Wi-Fi | `http://<computer's IPv4>:8000` |
| Android emulator, on the computer running the server | `http://10.0.2.2:8000` |
| iOS simulator, on the computer running the server | `http://127.0.0.1:8000` |

Keep this address in **one configuration file**: it changes with the Wi-Fi network.

- **`http`, not `https`.** Android and iOS may block plain `http`, mostly in release builds. If so, allow it in the app's settings (`usesCleartextTraffic` on Android, App Transport Security on iOS).
- **Running the app in a web browser** (Expo web) works when the server runs with `DEBUG=True`. Otherwise, add the app's address to `CORS_ORIGINS` in the server's `.env`.
- **To work alone**, you can install the backend on your own computer (see the README). Your data is then separate from everyone else's.

### Demo accounts

Password for all of them: `RahmaDemo2026!` (created by `python manage.py seed --demo`)

| Email | Role |
|---|---|
| `donateur@demo.tn`, `donateur2@demo.tn` | `donateur` |
| `beneficiaire@demo.tn` | `beneficiaire` |
| `association@demo.tn` | `association`, verified |
| `association2@demo.tn` | `association`, not verified |
| `livreur@demo.tn` | `logistique` |

---

## 2. Rules for every call

- Send and receive **JSON**, except when sending a photo (section 5).
- Every address ends with **`/`**. Without it, `POST` calls fail.
- Send the token on every call, except login, sign-up, password reset and categories:

```
Authorization: Bearer <access>
```

- Add `Accept-Language: fr` or `ar` to choose the language of messages and labels.

### Lists come in pages

Most lists return 20 items at a time. The items are in `results`, and `next` is the address of the next page, or `null`:

```json
{ "count": 6, "next": null, "previous": null, "results": [ ... ] }
```

Two lists are returned directly, without pages: `/api/categories/` and the `dons-compatibles/` lists.

### Formats

| Type | Format | Example |
|---|---|---|
| Date and time | ISO 8601, with time zone | `2026-12-24T23:22:18.981107+01:00` |
| Date only (`date_limite`) | `YYYY-MM-DD` | `2026-12-31` |
| `latitude`, `longitude` | **text**, 6 decimals at most | `"36.806500"` |
| `distance_km` of a donation, `distance_livreur_km` | number or `null` | `13.5` |
| `distance_km` of a mission | **text** or `null` | `"6.80"` |

For statuses, use the **code** in your logic (`"statut": "RESERVE"`) and show the **label** on screen (`"statut_label": "Réservé"`).

### Errors

| Code | Meaning | What the app should do |
|---|---|---|
| 400 | Invalid field, or action not possible now | Show the message |
| 401 | Missing or expired token, or wrong login | Refresh the token, or go back to login |
| 403 | Not allowed for this role or account | Show the message |
| 404 | Doesn't exist, or not visible to this user | Show "not found" |
| 429 | Too many attempts | Ask the user to wait |

There are **two error formats**, so handle both:

```json
{ "detail": "Votre association doit être vérifiée par un administrateur pour réserver des dons." }
```

```json
{ "quantite": ["Assurez-vous que cette valeur est supérieure ou égale à 1."], "categorie": ["Ce champ est obligatoire."] }
```

**Limits per IP address:** 10 calls per minute for login, sign-up and password change together, and 5 password resets per hour.

---

## 3. Log in and stay logged in

**Log in:** `POST /api/auth/login/`

```json
{ "email": "association@demo.tn", "password": "RahmaDemo2026!" }
```

```json
{
  "access": "eyJ...",
  "refresh": "eyJ...",
  "user": {
    "id": 3, "email": "association@demo.tn", "nom": "Association Rahma Tunis",
    "role": "association", "ville": "Tunis", "latitude": "36.806500", "longitude": "10.181500",
    "profil": { "statut_verification": "VERIFIEE" }
  }
}
```

(Shortened: the real answer has a few more fields.) Use `user.role` to choose which screens to show.

**Tokens**
- `access` lasts **30 minutes**. Send it on every call.
- `refresh` lasts **7 days**. It is only used to get a new `access`.
- When a call answers 401, call `POST /api/auth/refresh/` with `{"refresh": "..."}`.
- ⚠️ Each refresh returns a **new `refresh` too, and the old one stops working**. Save both every time, and never send two refresh calls at once.
- If the refresh call itself answers 401, send the user back to login.
- Keep the tokens in the phone's secure storage.

**Log out:** `POST /api/auth/logout/` with `{"refresh": "..."}` → 205, with no content.

### Example in JavaScript

It handles the token, the refresh and both error formats. The same logic applies in any language.

```js
const BASE = "http://192.168.1.20:8000"; // your server
let tokens = null;                       // { access, refresh }: save them in secure storage
let refreshing = null;

function errorText(data) {
  if (data && data.detail) return data.detail;
  if (data) return Object.entries(data).map(([field, msgs]) => `${field}: ${[].concat(msgs).join(" ")}`).join("\n");
  return "Erreur inconnue";
}

async function refreshTokens() {
  const res = await fetch(BASE + "/api/auth/refresh/", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ refresh: tokens.refresh }),
  });
  tokens = res.ok ? await res.json() : null; // null: go back to the login screen
  return tokens !== null;
}

async function api(path, { method = "GET", body, retry = true } = {}) {
  const isForm = body instanceof FormData;
  const headers = { "Accept-Language": "fr" };
  if (tokens) headers.Authorization = "Bearer " + tokens.access;
  if (body && !isForm) headers["Content-Type"] = "application/json";

  const res = await fetch(BASE + path, { method, headers, body: isForm ? body : body && JSON.stringify(body) });

  if (res.status === 401 && tokens && retry) {
    refreshing = refreshing || refreshTokens().finally(() => { refreshing = null; }); // one refresh at a time
    if (await refreshing) return api(path, { method, body, retry: false });
  }
  const text = await res.text();
  const data = text ? JSON.parse(text) : null;
  if (!res.ok) throw Object.assign(new Error(errorText(data)), { status: res.status, data });
  return data;
}

async function login(email, password) {
  tokens = null;
  const data = await api("/api/auth/login/", { method: "POST", body: { email, password } });
  tokens = { access: data.access, refresh: data.refresh };
  return data.user;
}
```

---

## 4. Accounts

**Sign up:** `POST /api/auth/register/` → 201, with the same answer as login (the user is logged in directly).

```json
{
  "nom": "Magasin Test", "email": "magasin@example.com", "password": "...",
  "role": "donateur", "telephone": "", "ville": "Sfax",
  "profil": { "type_donateur": "magasin" }
}
```

| `role` | Fields allowed in `profil` (optional) |
|---|---|
| `donateur` | `type_donateur`: `particulier`, `restaurant`, `supermarche`, `entreprise`, `ecole`, `magasin`, `organisation` |
| `association` | `numero_enregistrement`, `description` |
| `beneficiaire` | `taille_foyer`, `situation` |
| `logistique` | none |

- An `admin` account can't be created from the app.
- A new association must be **verified by an administrator** before it can see requests or reserve donations. Check `user.profil.statut_verification` (`EN_ATTENTE`, `VERIFIEE`, `REFUSEE`).

**Position.** Distances need coordinates. The server finds them in this order:
1. the `latitude` and `longitude` you send (best: the phone's GPS);
2. otherwise, the city name in `ville`, if it is a known Tunisian city (`Sfax`, or `La Marsa, Tunis`).

So always send at least `ville`, at sign-up and when the user changes city. Send both coordinates or none.

GPS values from the phone have too many decimals and would be refused: round them to 6, for example with `value.toFixed(6)`.

**Profile:** `GET` and `PATCH /api/auth/me/`. In `PATCH`, send only the fields that change.

**Password**
- Change: `POST /api/auth/password/change/` with `{"old_password", "new_password"}` → new tokens; save them.
- Forgotten: `POST /api/auth/password/reset/` with `{"email"}`. The user receives a link to a page of the website where they choose the new password, so the app needs no screen for it. In development, the email is printed in the server's window.

---

## 5. Publish a donation, with a photo

`POST /api/dons/` (role `donateur`). Without a photo, send JSON. With a photo, send a form (`multipart/form-data`):

```js
const form = new FormData();
form.append("titre", "Pain du jour");
form.append("categorie", "1");            // id from /api/categories/
form.append("description", "30 pains");
form.append("quantite", "30");
form.append("etat", "Frais");
form.append("localisation", "Tunis");
form.append("latitude", "36.806500");
form.append("longitude", "10.181500");
form.append("photo", photo);              // see below
const don = await api("/api/dons/", { method: "POST", body: form });
```

- **React Native:** `photo` is `{ uri, name: "photo.jpg", type: "image/jpeg" }`.
- Don't set `Content-Type` yourself for a form: `fetch` adds it.
- JPEG, PNG or WEBP, 5 MB at most.
- In the answers, `photo` is a full address you can display directly, or `null`.
- `etat` must be exactly one of: `Neuf`, `Très bon`, `Bon`, `Usagé`, `Frais`, `Emballé`.
- `date_limite` is optional.
- `latitude` and `longitude` are optional. Without them, the server uses the city named in `localisation`; if it doesn't know that place, it uses the donor's saved position. Help requests work the same way.

---

## 6. The full story, call by call

A beneficiary asks for a laptop and receives it. Each line is one call, by the role shown.

| # | Role | Call | Body |
|---|---|---|---|
| 1 | `beneficiaire` | `POST /api/demandes/` | `{titre, categorie, description, quantite, motif, priorite, localisation}` |
| 2 | `association` | `POST /api/demandes/<id>/statut/` | `{"statut": "VALIDE"}` |
| 3 | `association` | `GET /api/demandes/<id>/dons-compatibles/` | none; donations with `score` and `criteres`, best first |
| 4 | `association` | `POST /api/demandes/<id>/reserver/` | `{"don": <id>}` |
| 5 | `donateur` | `GET /api/reservations/?statut=EN_ATTENTE` | none |
| 6 | `donateur` | `POST /api/reservations/<id>/reponse/` | `{"statut": "CONFIRMEE"}` or `"REFUSEE"` |
| 7 | `association` | `POST /api/missions/` | `{"don": <id>}` |
| 8 | `logistique` | `GET /api/missions/` | none; free missions, closest first |
| 9 | `logistique` | `POST /api/missions/<id>/avancer/` | `{"statut": "ACCEPTE"}`, then `{"statut": "EN_ROUTE"}` |
| 10 | `logistique` | `POST /api/scan/` | `{"code": "<QR text or reference>"}` → collection confirmed |
| 11 | `logistique` | `POST /api/missions/<id>/avancer/` | `{"statut": "EN_LIVRAISON"}` |
| 12 | `beneficiaire` | `POST /api/scan/` | `{"code": "..."}` → delivery confirmed, request `RECU` |

- **Missions:** each mission has `etape_suivante` (`{statut, libelle}`). Show `libelle` on the button and send `statut`: the app doesn't need to know the order. It is `null` when the mission is finished.
- **QR code:** send the scanned text **exactly as it is**, or the reference typed by hand (`RAHMA-DON-2026-0003`). To display a donation's code, `GET /api/dons/<id>/qr/` returns an SVG image; it needs the token too.
- **Without a driver:** the donor sends `COLLECTE`, then the association `RECU`, then `DISTRIBUE`, to `POST /api/dons/<id>/statut/`.

### Statuses

| Object | Codes |
|---|---|
| Donation | `DISPONIBLE` → `RESERVE` → `COLLECTE` → `RECU` → `DISTRIBUE`, or `ANNULE` |
| Request | `EN_ATTENTE` → `VALIDE` → `DON_TROUVE` → `EN_LIVRAISON` → `RECU`, or `REFUSE`, `ANNULEE` |
| Reservation | `EN_ATTENTE` → `CONFIRMEE` or `REFUSEE`, `ANNULEE` |
| Mission | `CREE` → `ACCEPTE` → `EN_ROUTE` → `RECUPERE` → `EN_LIVRAISON` → `LIVRE` |
| Need | `ACTIF` → `SATISFAIT` or `ANNULE` |
| Report | `OUVERT` → `EN_COURS` → `TRAITE` |

Priorities: `FAIBLE`, `MOYENNE`, `ELEVEE`, `URGENTE`.

---

## 7. Notifications

`GET /api/notifications/?unread=1` returns the unread ones, and its `count` can be used for the badge. There are no push notifications: call it when the app opens, then from time to time (the website checks every 15 seconds).

`lien` is a website address. Use it to open the right screen:

| `lien` | Screen |
|---|---|
| `/dons/<id>/` | Donation |
| `/demandes/<id>/` | Request |
| `/livraisons/<id>/` | Mission |
| anything else | Just show the message |

Mark as read: `POST /api/notifications/<id>/lue/`, or `POST /api/notifications/lire-toutes/` for all.

---

## 8. Which addresses for which role

| Role | Main addresses |
|---|---|
| Everyone | `auth/me/`, `tableau-de-bord/`, `impact/`, `notifications/`, `signalements/`, `categories/` |
| `donateur` | `mes-dons/`, `dons/` (publish), `dons/<id>/`, `reservations/` |
| `beneficiaire` | `demandes/`, `scan/` |
| `association` | `dons/`, `demandes/`, `besoins/`, `reservations/`, `missions/`, `stock/`, `scan/` |
| `logistique` | `missions/`, `scan/` |

All of them start with `/api/`. The details (body, parameters, answer) are in the [README](README.md#api-rest-application-mobile).

---

## 9. Moving from your own backend

1. Put the base address in one configuration file.
2. Replace your login with section 3, and test it with a demo account.
3. Compare your endpoints with the README, and **send us a list of what is missing**. We add it to the API; please don't work around it in the app.
4. Replace the calls screen by screen. Start with the donor, the simplest role.
5. Play the story in section 6 together, half on the phone and half on the website.

Accounts and data in your old database are **not** copied: start again with the demo accounts.

**Not in the API yet:** lists of users, associations and inactive categories for an administrator. The actions exist (block a user, verify an association), but the app has no way to list them. Tell us if your app has admin screens.

## If something goes wrong

| Problem | Likely cause |
|---|---|
| The phone can't reach the server | Different Wi-Fi, server not started with `0.0.0.0:8000`, or blocked by the Windows firewall |
| It worked yesterday | The computer's IPv4 address changed: run `ipconfig` again |
| 401 on every call | `Authorization` header missing, or without the word `Bearer` |
| Suddenly logged out | The new `refresh` wasn't saved after a refresh, or two refresh calls were sent at once |
| 500 error on a `POST` | The final `/` is missing in the address |
| `distance_km` is always `null` | The user has no coordinates: send a known city (`ville`) or the GPS position with `PATCH /api/auth/me/` |
| An association sees no requests | It isn't verified yet |
| 404 on something that exists | This user isn't allowed to see it |
