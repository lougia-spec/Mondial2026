// Vue « Suivi » : température de la pièce, consigne et fonctionnement du poêle.
const PERIODES = [[24, "24 heures"], [168, "7 jours"], [720, "30 jours"]];
const PHASES = ["Éteint", "Allumage", "En chauffe", "Pause éco", "Extinction", "Alarme"];
const CLASSES = { 1: "allumage", 2: "chauffe", 5: "alarme" };
const HAUTEUR = 220, GAUCHE = 34, DROITE = 10, HAUT = 10, BANDE = 14;

const svg = (nom, attributs = {}, texte) => {
  const n = document.createElementNS("http://www.w3.org/2000/svg", nom);
  for (const [k, v] of Object.entries(attributs)) n.setAttribute(k, v);
  if (texte !== undefined) n.textContent = texte;
  return n;
};
const heure = (t) => new Date(t * 1000).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });
const jourCourt = (d) => d.toLocaleDateString("fr-FR", { weekday: "short", day: "numeric" });
function duree(s) {
  const m = Math.round(s / 60);
  return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")}`;
}

export function creerSuivi({ el, api, degres, dire, racine }) {
  let heures = 24, donnees = null, charge = 0, demande = 0, ouvert = false;

  async function charger() {
    const numero = ++demande;
    charge = Date.now();
    racine.classList.add("attente");
    try {
      const d = await api("GET", `historique?heures=${heures}`);
      if (numero !== demande) return; // une autre période a été choisie entre-temps
      donnees = d;
      dessiner();
    } catch (e) {
      dire(e.message);
    } finally {
      if (numero === demande) racine.classList.remove("attente");
    }
  }

  function dessiner() {
    const deplie = racine.querySelector("details")?.open;
    const { mesures, bilan } = donnees;
    const blocs = [
      el("h1", {}, "Suivi"),
      el("div", { className: "periodes", role: "group", "aria-label": "Période" }, PERIODES.map(([h, nom]) =>
        el("button", { "aria-pressed": String(h === heures), onclick: () => { heures = h; charger(); } }, nom))),
    ];
    if (!mesures.length) {
      racine.replaceChildren(...blocs, el("p", { className: "bandeau" },
        "Pas encore de mesures sur cette période. Les courbes se remplissent tant que l'appli tourne et que le poêle répond."));
      return;
    }
    const cadre = el("div", { className: "graphe" });
    const chiffre = (nom, valeur) => el("div", {}, el("span", { className: "doux" }, nom), el("strong", {}, valeur));
    racine.replaceChildren(...blocs,
      el("div", { className: "carte chiffres" },
        chiffre("Temps de marche", duree(bilan.marche)),
        chiffre("Allumages", String(bilan.allumages)),
        chiffre("Pièce, mini à maxi", bilan.mini === null ? "–" : `${bilan.mini.toLocaleString("fr-FR")} à ${degres(bilan.maxi)}`)),
      el("div", { className: "carte" },
        el("h2", {}, "Température et fonctionnement"),
        el("div", { className: "legende" }, [["piece", "Pièce"], ["consigne", "Consigne"], ["allumage", "Allumage"], ["chauffe", "En chauffe"]]
          .map(([c, nom]) => el("span", {}, el("i", { className: c }), nom))),
        cadre),
      el("details", { className: "carte", open: Boolean(deplie) }, el("summary", {}, "Voir les chiffres"), tableau()));
    tracer(cadre);
  }

  function tableau() {
    const ligne = (type, cases) => el("tr", {}, cases.map((c) => el(type, {}, c)));
    if (heures > 24) {
      return el("table", {}, el("thead", {}, ligne("th", ["Jour", "Marche", "Allumages", "Pièce"])),
        el("tbody", {}, donnees.jours.map((j) => ligne("td", [jourCourt(new Date(`${j.jour}T12:00`)), duree(j.marche),
          String(j.allumages), `${j.mini.toLocaleString("fr-FR")} à ${degres(j.maxi)}`]))));
    }
    const lignes = [];
    for (let t = Math.floor(donnees.fin / 3600) * 3600; t >= donnees.debut; t -= 3600) {
      const m = mesureA(t);
      if (m) lignes.push(ligne("td", [heure(t), degres(m[1]), degres(m[2]), PHASES[m[3]]]));
    }
    return el("table", {}, el("thead", {}, ligne("th", ["Heure", "Pièce", "Consigne", "Poêle"])), el("tbody", {}, lignes));
  }

  /** Dernière mesure connue à l'instant t, ou null s'il en manque. */
  function mesureA(t) {
    const { mesures, trou } = donnees;
    let a = 0, b = mesures.length;
    while (a < b) {
      const m = (a + b) >> 1;
      if (mesures[m][0] <= t) a = m + 1; else b = m;
    }
    return a && t - mesures[a - 1][0] <= trou ? mesures[a - 1] : null;
  }

  function tracer(cadre) {
    const { mesures, debut, fin, trou } = donnees;
    const largeur = cadre.clientWidth, droite = largeur - DROITE;
    const bas = HAUTEUR - 24 - BANDE - 10;
    if (!largeur) return;
    const temps = mesures.flatMap((m) => [m[1], m[2]]).filter((v) => v !== null);
    if (!temps.length) return;
    let mini = Math.floor(temps.reduce((a, b) => Math.min(a, b), Infinity)) - 1;
    let maxi = Math.ceil(temps.reduce((a, b) => Math.max(a, b), -Infinity)) + 1;
    const pas = maxi - mini > 12 ? 5 : maxi - mini > 5 ? 2 : 1;
    mini = Math.floor(mini / pas) * pas;
    maxi = Math.ceil(maxi / pas) * pas;
    const x = (t) => GAUCHE + ((t - debut) / (fin - debut)) * (droite - GAUCHE);
    const y = (v) => bas - ((v - mini) / (maxi - mini)) * (bas - HAUT);
    const s = svg("svg", { width: largeur, height: HAUTEUR, tabindex: 0, role: "img",
      "aria-label": "Courbes de la température et de la consigne. Les valeurs sont dans « Voir les chiffres »." });

    for (let v = mini; v <= maxi; v += pas) {
      s.append(svg("line", { class: "grille", x1: GAUCHE, x2: droite, y1: y(v), y2: y(v) }),
        svg("text", { x: GAUCHE - 6, y: y(v) + 4, "text-anchor": "end" }, `${v}°`));
    }
    for (const [t, texte] of graduations(debut, fin, largeur)) {
      const px = x(t);
      s.append(svg("line", { class: "grille", x1: px, x2: px, y1: bas + 10 + BANDE, y2: bas + 14 + BANDE }));
      if (px > GAUCHE + 8 && px < droite - (heures === 720 ? 20 : 12)) s.append(svg("text", { x: px, y: HAUTEUR - 4, "text-anchor": "middle" }, texte));
    }

    // Tracés, interrompus là où il manque des mesures.
    let piece = "", consigne = "", bloc = null;
    const blocs = [];
    mesures.forEach((m, i) => {
      const precedente = mesures[i - 1];
      const suite = i > 0 && m[0] - precedente[0] <= trou;
      const jusque = mesures[i + 1] && mesures[i + 1][0] - m[0] <= trou ? mesures[i + 1][0] : mesures[i + 1] ? m[0] : Math.min(fin, m[0] + trou);
      if (m[1] !== null) {
        piece += `${suite && precedente[1] !== null ? "L" : "M"}${x(m[0]).toFixed(1)},${y(m[1]).toFixed(1)}`;
        if (!mesures[i + 1]) piece += `H${x(jusque).toFixed(1)}`;
      }
      if (m[2] !== null) {
        consigne += suite && precedente[2] !== null ? `V${y(m[2]).toFixed(1)}` : `M${x(m[0]).toFixed(1)},${y(m[2]).toFixed(1)}`;
        consigne += `H${x(jusque).toFixed(1)}`;
      }
      if (bloc && suite && bloc.phase === m[3]) bloc.fin = jusque;
      else blocs.push((bloc = { phase: m[3], debut: m[0], fin: jusque }));
    });
    s.append(svg("rect", { class: "fond-bande", x: GAUCHE, y: bas + 10, width: droite - GAUCHE, height: BANDE }));
    for (const b of blocs) {
      if (CLASSES[b.phase]) {
        s.append(svg("rect", { class: CLASSES[b.phase], x: x(b.debut), y: bas + 10, width: Math.max(1.5, x(b.fin) - x(b.debut)), height: BANDE }));
      }
    }
    s.append(svg("path", { class: "consigne", d: consigne }), svg("path", { class: "piece", d: piece }));

    const curseur = svg("line", { class: "curseur", y1: HAUT, y2: bas + 10 + BANDE, visibility: "hidden" });
    const point = svg("circle", { class: "point", r: 5, visibility: "hidden" });
    s.append(curseur, point);
    const bulle = el("div", { className: "bulle", hidden: true });
    cadre.replaceChildren(s, bulle);

    let instant = fin;
    const cacher = () => { bulle.hidden = true; for (const n of [curseur, point]) n.setAttribute("visibility", "hidden"); };
    const montrer = (t) => {
      instant = Math.max(debut, Math.min(fin, t));
      const m = mesureA(instant), px = x(instant);
      curseur.setAttribute("x1", px);
      curseur.setAttribute("x2", px);
      curseur.setAttribute("visibility", "visible");
      const visible = m && m[1] !== null;
      point.setAttribute("visibility", visible ? "visible" : "hidden");
      if (visible) { point.setAttribute("cx", px); point.setAttribute("cy", y(m[1])); }
      const rang = (c, valeur, nom) => el("div", {}, el("i", { className: c }), el("strong", {}, valeur), ` ${nom}`);
      const quand = heures === 24 ? heure(instant) : `${jourCourt(new Date(instant * 1000))}, ${heure(instant)}`;
      bulle.replaceChildren(el("div", { className: "doux" }, quand),
        ...(m ? [rang("piece", degres(m[1]), "pièce"), rang("consigne", degres(m[2]), "consigne"), rang(CLASSES[m[3]] ?? "arret", PHASES[m[3]], "")]
          : ["Pas de mesure"]));
      bulle.hidden = false;
      const w = bulle.offsetWidth;
      bulle.style.left = `${px + 12 + w > largeur ? Math.max(0, px - 12 - w) : px + 12}px`;
    };
    const suivre = (e) => montrer(debut + ((e.clientX - s.getBoundingClientRect().left - GAUCHE) / (droite - GAUCHE)) * (fin - debut));
    s.addEventListener("pointerdown", suivre);
    s.addEventListener("pointermove", suivre);
    s.addEventListener("pointerleave", (e) => { if (e.pointerType === "mouse") cacher(); });
    s.addEventListener("blur", cacher);
    s.addEventListener("keydown", (e) => {
      const sens = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
      if (e.key === "Escape") cacher();
      if (sens) { e.preventDefault(); montrer(instant + (sens * (fin - debut)) / 96); }
    });
  }

  function graduations(debut, fin, largeur) {
    const sortie = [], d = new Date(debut * 1000);
    if (heures === 24) {
      const pas = largeur < 480 ? 6 : 3;
      d.setMinutes(0, 0, 0);
      while (d.getTime() / 1000 < fin) {
        if (d.getHours() % pas === 0 && d.getTime() / 1000 >= debut) sortie.push([d.getTime() / 1000, `${d.getHours()} h`]);
        d.setTime(d.getTime() + 36e5);
      }
      return sortie;
    }
    d.setHours(0, 0, 0, 0);
    for (let i = 1; ; i++) {
      d.setDate(d.getDate() + 1);
      const t = d.getTime() / 1000;
      if (t >= fin) return sortie;
      if (heures === 168) sortie.push([t, d.toLocaleDateString("fr-FR", { weekday: "short" })]);
      else if (i % 7 === 1) sortie.push([t, d.toLocaleDateString("fr-FR", { day: "numeric", month: "short" })]);
    }
  }

  addEventListener("resize", () => {
    const cadre = racine.querySelector(".graphe");
    if (cadre && !racine.hidden) tracer(cadre);
  });

  return {
    ouvrir() {
      if (!ouvert) racine.replaceChildren(el("h1", {}, "Suivi"));
      ouvert = true;
      charger();
    },
    // Toutes les minutes, sauf pendant la lecture d'un point de la courbe.
    actualiser() {
      const lecture = racine.querySelector(".bulle:not([hidden])");
      if (Date.now() - charge > 60000 && !lecture) charger();
    },
  };
}
