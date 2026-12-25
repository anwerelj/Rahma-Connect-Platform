// Carte des dons et des missions (BF9) : partials/carte.html fournit les données.
(function () {
  var zone = document.getElementById("carte");
  var donnees = document.getElementById("carte-donnees");
  if (!zone || !donnees) return;
  donnees = JSON.parse(donnees.textContent);

  if (!window.L) {  // Leaflet n'a pas pu être chargé (pas d'Internet)
    zone.hidden = true;
    document.getElementById("carte-legende").hidden = true;
    document.getElementById("carte-erreur").hidden = false;
    return;
  }

  var carte = L.map(zone, { scrollWheelZoom: false });
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19,
    // OpenStreetMap refuse les images demandées sans origine (Django n'en envoie pas par défaut).
    referrerPolicy: "strict-origin-when-cross-origin",
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
  }).addTo(carte);

  // textContent uniquement : les titres sont saisis par les utilisateurs.
  function contenu(point) {
    var liste = document.createElement("ul");
    liste.className = "carte-liste";
    liste.dir = document.documentElement.dir;
    point.items.forEach(function (item) {
      var li = document.createElement("li");
      var titre = document.createElement(item.lien ? "a" : "strong");
      titre.textContent = item.titre;
      titre.dir = "auto";
      if (item.lien) titre.href = item.lien;
      li.appendChild(titre);
      if (item.detail) {
        var detail = document.createElement("small");
        detail.className = "muted block";
        detail.dir = "auto";
        detail.textContent = item.detail;
        li.appendChild(detail);
      }
      liste.appendChild(li);
    });
    return liste;
  }

  donnees.trajets.forEach(function (trajet) {
    L.polyline(trajet, { color: "#1f8a70", weight: 3, dashArray: "6 8", interactive: false }).addTo(carte);
  });

  var occupes = {};  // repères déjà posés à cet endroit : les suivants sont décalés
  donnees.points.forEach(function (point) {
    var cle = point.position.join();
    var rang = occupes[cle] || 0;
    occupes[cle] = rang + 1;
    var nombre = point.items.length;
    var legende = document.querySelector('#carte-legende [data-type="' + point.type + '"]');
    legende.hidden = false;
    L.marker(point.position, {
      title: nombre === 1 ? point.items[0].titre : legende.textContent + " (" + nombre + ")",
      icon: L.divIcon({
        className: "carte-pin carte-" + point.type,
        html: nombre > 1 ? String(nombre) : "",
        iconSize: [28, 28],
        iconAnchor: [14 - 30 * rang, 14],
        popupAnchor: [30 * rang, -14]
      })
    }).bindPopup(contenu(point), { maxHeight: 220 }).addTo(carte);
  });

  carte.fitBounds(donnees.points.map(function (p) { return p.position; }), { padding: [40, 40], maxZoom: 13 });
})();
