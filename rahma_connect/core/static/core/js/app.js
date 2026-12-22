// ---- Traduction (BF12) ----
// Les textes sont écrits en français ; base.html fournit leur traduction dans #textes-js.
// Tout nouveau texte doit aussi être ajouté à TEXTES_JS (core/context_processors.py).
var textesJs = document.getElementById("textes-js");
var traductions = textesJs ? JSON.parse(textesJs.textContent) : {};
function t(texte) { return traductions[texte] || texte; }

// ---- Menu mobile (bouton hamburger) ----
// Sur mobile la sidebar est cachée, ce bouton l'ouvre/ferme.
var menuBtn = document.getElementById("menu-btn");
var sidebar = document.getElementById("sidebar");
if (menuBtn && sidebar) {
  menuBtn.addEventListener("click", function () {
    sidebar.classList.toggle("open");
  });
  // Fermer la sidebar en cliquant en dehors
  document.addEventListener("click", function (e) {
    if (sidebar.classList.contains("open") &&
        !sidebar.contains(e.target) &&
        e.target !== menuBtn) {
      sidebar.classList.remove("open");
    }
  });
}

// ---- Messages flash disparaissent après 5 secondes ----
setTimeout(function () {
  document.querySelectorAll(".flash-wrap .flash-success").forEach(function (el) {
    el.style.transition = "opacity .5s";
    el.style.opacity = "0";
    setTimeout(function () { el.remove(); }, 600);
  });
}, 5000);

// ---- Bouton & menu déroulant de notifications ----
var notifBtn = document.getElementById("notif-btn");
var notifDropdown = document.getElementById("notif-dropdown");
var notifBadge = document.getElementById("notif-badge");
var notifClear = document.getElementById("notif-clear");

if (notifBtn && notifDropdown) {
  notifBtn.addEventListener("click", function (e) {
    e.stopPropagation();
    var isOpen = notifDropdown.classList.toggle("open");
    notifBtn.setAttribute("aria-expanded", isOpen ? "true" : "false");
  });

  // Fermer le dropdown en cliquant à l'extérieur
  document.addEventListener("click", function (e) {
    if (!notifDropdown.contains(e.target) && e.target !== notifBtn) {
      notifDropdown.classList.remove("open");
      notifBtn.setAttribute("aria-expanded", "false");
    }
  });

  // Action marquer tout comme lu
  if (notifClear) {
    notifClear.addEventListener("click", function (e) {
      e.stopPropagation();
      var csrfInput = document.querySelector("#notif-csrf input[name='csrfmiddlewaretoken']");
      fetch("/notifications/lire-toutes/", {
        method: "POST",
        headers: csrfInput ? {"X-CSRFToken": csrfInput.value} : {}
      }).then(function (response) {
        if (!response.ok) throw new Error("Lecture impossible");
        document.querySelectorAll(".notif-item.unread").forEach(function (el) {
          el.classList.remove("unread");
        });
        document.querySelectorAll(".notif-dot").forEach(function (dot) {
          dot.remove();
        });
        if (notifBadge) {
          notifBadge.textContent = "0";
          notifBadge.classList.add("hidden");
        }
        currentUnread = 0;
      }).catch(function (error) {
        console.error("Impossible de marquer les notifications comme lues.", error);
      });
    });
  }

}

// Cacher le badge si le compteur est 0 dès le départ et rafraîchir en direct
var notifList = document.getElementById("notif-list");

function renderNotifications(items) {
  if (!notifList) return;
  notifList.innerHTML = "";
  if (!items || items.length === 0) {
    var empty = document.createElement("p");
    empty.className = "notif-empty";
    empty.textContent = t("Aucune notification");
    notifList.appendChild(empty);
    return;
  }
  items.forEach(function (n) {
    var link = document.createElement("a");
    link.className = "notif-item" + (n.lue ? "" : " unread");
    link.href = n.open_url || ("/notifications/" + n.id + "/ouvrir/");
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.setAttribute("aria-label", t("Ouvrir la notification :") + " " + n.titre);

    if (!n.lue) {
      var dot = document.createElement("span");
      dot.className = "notif-dot";
      link.appendChild(dot);
    }

    var body = document.createElement("div");
    var p = document.createElement("p");
    p.className = "notif-text";
    var strong = document.createElement("strong");
    strong.textContent = n.titre;
    p.appendChild(strong);
    if (n.message) {
      p.appendChild(document.createElement("br"));
      p.appendChild(document.createTextNode(n.message));
    }
    body.appendChild(p);

    var time = document.createElement("small");
    time.className = "notif-time";
    time.textContent = n.date_label || n.date;
    body.appendChild(time);

    link.appendChild(body);
    notifList.appendChild(link);
  });
}

if (notifBadge) {
  var count = parseInt(notifBadge.textContent, 10) || 0;
  if (count === 0) notifBadge.classList.add("hidden");

  var currentUnread = count;
  var currentLatestId = notifBadge.dataset.latestId || "";
  var pendingCount = document.getElementById("pending-count");
  var currentPendingCount = pendingCount ? pendingCount.dataset.pendingCount : null;
  setInterval(function () {
    fetch("/notifications/statut/", {
      headers: {"Accept": "application/json"},
      credentials: "same-origin"
    }).then(function (response) {
      if (!response.ok) throw new Error("Statut indisponible");
      return response.json();
    }).then(function (status) {
      var latestId = status.latest_id === null ? "" : String(status.latest_id);
      if (status.unread !== currentUnread || latestId !== currentLatestId) {
        currentUnread = status.unread;
        currentLatestId = latestId;
        notifBadge.textContent = String(status.unread);
        notifBadge.dataset.latestId = latestId;
        notifBadge.classList.toggle("hidden", status.unread === 0);
        renderNotifications(status.notifications);
      }
      if (pendingCount && status.pending_requests !== undefined &&
          String(status.pending_requests) !== currentPendingCount) {
        currentPendingCount = String(status.pending_requests);
        pendingCount.dataset.pendingCount = currentPendingCount;
        pendingCount.textContent = currentPendingCount;
      }
    }).catch(function (error) {
      console.error("Impossible de vérifier les notifications.", error);
    });
  }, 15000);
}

// ---- Bouton mode sombre / clair ----
function updateThemeButtons() {
  var currentTheme = document.documentElement.getAttribute("data-theme") || "light";
  var isDark = currentTheme === "dark";

  document.querySelectorAll(".theme-btn").forEach(function (btn) {
    btn.innerHTML = isDark ? "☀️" : "🌙";
    btn.setAttribute("aria-label", isDark ? t("Passer en mode clair") : t("Passer en mode sombre"));
    btn.title = isDark ? t("Passer en mode clair") : t("Passer en mode sombre");
  });
}

function setTheme(theme) {
  document.documentElement.setAttribute("data-theme", theme);
  try { localStorage.setItem("rc-theme", theme); } catch (e) {}
  updateThemeButtons();
}

// Initialiser tous les boutons thème de la page
document.querySelectorAll(".theme-btn").forEach(function (btn) {
  btn.addEventListener("click", function () {
    var currentTheme = document.documentElement.getAttribute("data-theme") || "light";
    setTheme(currentTheme === "dark" ? "light" : "dark");
  });
});

// Mettre à jour l'icône immédiatement
updateThemeButtons();

// ---- Géolocalisation des formulaires (BF9) ----
// Ajoute un bouton « Utiliser ma position » sous chaque champ ville / localisation
// (attribut data-geo). La position GPS remplit les champs cachés latitude / longitude.
// Sans GPS, le serveur déduit les coordonnées du nom de ville saisi.
document.querySelectorAll("input[data-geo]").forEach(function (input) {
  var form = input.form;
  var lat = form && form.querySelector('input[name="latitude"]');
  var lon = form && form.querySelector('input[name="longitude"]');
  if (!lat || !lon) return;

  var row = document.createElement("div");
  row.className = "geo-row";
  var btn = document.createElement("button");
  btn.type = "button";
  btn.className = "btn btn-ghost btn-sm";
  btn.textContent = "📍 " + t("Utiliser ma position");
  var status = document.createElement("span");
  status.className = "muted small";
  row.appendChild(btn);
  row.appendChild(status);
  input.insertAdjacentElement("afterend", row);

  function ok() { status.textContent = "✓ " + t("Position enregistrée"); }
  if (lat.value && lon.value) ok();

  // Nouveau lieu saisi à la main : l'ancienne position ne vaut plus,
  // le serveur la recalculera à partir du nom de ville.
  input.addEventListener("input", function () {
    lat.value = "";
    lon.value = "";
    status.textContent = "";
  });

  btn.addEventListener("click", function () {
    if (!navigator.geolocation) {
      status.textContent = t("La géolocalisation n'est pas disponible : indiquez votre ville.");
      return;
    }
    btn.disabled = true;
    status.textContent = t("Recherche de votre position…");
    navigator.geolocation.getCurrentPosition(function (pos) {
      lat.value = pos.coords.latitude.toFixed(6);
      lon.value = pos.coords.longitude.toFixed(6);
      btn.disabled = false;
      ok();
    }, function (err) {
      btn.disabled = false;
      status.textContent = err.code === 1
        ? t("Accès refusé : indiquez simplement votre ville.")
        : t("Position introuvable : indiquez simplement votre ville.");
    }, { enableHighAccuracy: false, timeout: 10000, maximumAge: 300000 });
  });
});

// ---- Scan du QR code d'un don (BF11) ----
// Utilise le lecteur de QR codes du navigateur (surtout sur mobile, en HTTPS ou localhost).
// S'il n'existe pas, le bouton reste caché et la référence se saisit à la main.
var scanZone = document.getElementById("scan-camera");
if (scanZone && "BarcodeDetector" in window && navigator.mediaDevices) {
  BarcodeDetector.getSupportedFormats().then(function (formats) {
    if (formats.indexOf("qr_code") !== -1) scanZone.hidden = false;
  }).catch(function () {});

  document.getElementById("scan-btn").addEventListener("click", function () {
    var btn = this;
    var video = document.getElementById("scan-video");
    var status = document.getElementById("scan-status");
    var stream = null;
    function arreter() {
      if (stream) stream.getTracks().forEach(function (piste) { piste.stop(); });
    }
    btn.disabled = true;
    navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" } }).then(function (flux) {
      stream = flux;
      var detector = new BarcodeDetector({ formats: ["qr_code"] });
      video.srcObject = stream;
      video.hidden = false;
      btn.hidden = true;
      status.textContent = t("Placez le QR code devant la caméra…");

      function chercher() {
        detector.detect(video).catch(function () { return []; }).then(function (codes) {
          if (!codes.length) {
            setTimeout(chercher, 250);
            return;
          }
          arreter();
          document.getElementById("scan-code").value = codes[0].rawValue;
          document.getElementById("scan-form").requestSubmit();
        });
      }
      return video.play().then(chercher);
    }).catch(function () {
      arreter();
      video.hidden = true;
      btn.hidden = false;
      btn.disabled = false;
      status.textContent = t("Caméra indisponible : saisissez la référence du don.");
    });
  });
}
