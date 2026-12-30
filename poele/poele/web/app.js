import { creerSuivi } from "./suivi.js";

const $ = (s) => document.querySelector(s);
const JOURS = ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche"];
const MODES = [["dynamic", "Dynamic : automatique"], ["confort", "Comfort : chaleur douce"], ["nuit", "Overnight : nuit, silencieux"],
  ["manuel", "Manual : puissance fixe"]];
const POWER = ["power", "Power : à fond 20 min"];
const PUISSANCES = [...[1, 2, 3, 4, 5].map((n) => [n, `Niveau ${n}`])];
const VENTILATIONS = [["", "Inchangée"], [6, "Auto"], [0, "Arrêtée"], ...[1, 2, 3, 4, 5].map((n) => [n, `Vitesse ${n}`])];
const REPLIS = [["eteint", "Éteint"], ["reduit", "Température réduite"]];

let vue = null;       // dernière réponse du serveur
let brouillon = null; // commande directe en préparation, null tant que rien n'est modifié
let onglet = "poele";

// ------------------------------------------------------------------ outils
function el(nom, props = {}, ...enfants) {
  const n = document.createElement(nom);
  for (const [k, v] of Object.entries(props)) {
    if (k in n && k !== "list") n[k] = v;
    else n.setAttribute(k, v);
  }
  n.append(...enfants.flat().filter((e) => e !== null && e !== undefined && e !== false));
  return n;
}
const degres = (t) => (t === null || t === undefined ? "–" : `${t.toLocaleString("fr-FR")} °C`);
const nombre = (v) => (v === "" ? null : Number(v));
const copie = (o) => JSON.parse(JSON.stringify(o));
const minutes = (h) => Number(h.slice(0, 2)) * 60 + Number(h.slice(3));

function quand(iso) {
  const d = new Date(iso);
  const heure = d.toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });
  const jour = (x) => new Date(x.getFullYear(), x.getMonth(), x.getDate());
  const ecart = Math.round((jour(d) - jour(new Date())) / 864e5);
  if (ecart === 0) return `aujourd'hui à ${heure}`;
  if (ecart === 1) return `demain à ${heure}`;
  if (ecart === -1) return `hier à ${heure}`;
  return `${d.toLocaleDateString("fr-FR", { weekday: "long", day: "numeric", month: "long" })} à ${heure}`;
}

function choix(options, valeur, props = {}) {
  const s = el("select", props, options.map(([v, t]) => el("option", { value: v }, t)));
  s.value = valeur ?? "";
  return s;
}
const champTemp = (valeur) =>
  el("input", { type: "number", min: 5, max: 30, step: 0.5, value: valeur, required: true, inputMode: "decimal" });

let minuterie;
function dire(texte) {
  $("#message").textContent = texte;
  clearTimeout(minuterie);
  minuterie = setTimeout(() => ($("#message").textContent = ""), 5000);
}

async function api(methode, chemin, corps) {
  let r;
  try {
    r = await fetch(`/api/${chemin}`, {
      method: methode,
      headers: corps ? { "Content-Type": "application/json" } : {},
      body: corps && JSON.stringify(corps),
    });
  } catch {
    throw new Error("Le serveur de l'appli est injoignable.");
  }
  const donnees = await r.json().catch(() => ({}));
  if (r.status === 401) montrerConnexion();
  if (!r.ok) throw new Error(donnees.erreur || "Une erreur est survenue.");
  return donnees;
}

async function agir(promesse, succes) {
  try {
    vue = await promesse;
    dessiner();
    if (succes) dire(succes);
    return true;
  } catch (e) {
    dire(e.message);
    return false;
  }
}
const enregistrer = (config, succes = "Enregistré") => agir(api("PUT", "config", config), succes);

// ------------------------------------------------------------------ poêle
const decrire = (c) =>
  !c.marche ? "éteint" : `${degres(c.temp)}, mode ${nomMode(c.mode)}${c.puissance && c.mode === "manuel" ? `, puissance ${c.puissance}` : ""}`;
const nomMode = (m) => ([...MODES, POWER].find(([v]) => v === m)?.[1] ?? "inconnu").split(" :")[0];
const LIAISONS = {
  connexion: "Connexion au poêle en cours. Cela prend en général moins d'une minute.",
  erreur: "Le service MCZ est injoignable. Vérifiez la connexion Internet de l'appareil où tourne l'appli. Nouvel essai automatique.",
  silence: "Le service MCZ répond, mais pas encore le poêle. Si cela dure plus de deux minutes, vérifiez que le poêle est sous tension et que la box fonctionne, puis le numéro de série et l'adresse MAC.",
};

/** Listes Mode, Puissance et Ventilation : seules celles qui servent au mode choisi sont visibles. */
function champsMode(o, modes, changer) {
  const puissance = el("label", {}, "Puissance", choix(PUISSANCES, o.puissance ?? 3, { onchange: (e) => changer({ puissance: Number(e.target.value) }) }));
  const ventilation = el("label", {}, "Ventilation", choix(VENTILATIONS, o.ventilation, { onchange: (e) => changer({ ventilation: nombre(e.target.value) }) }));
  const adapter = () => {
    puissance.hidden = o.mode !== "manuel";
    ventilation.hidden = !["manuel", "dynamic"].includes(o.mode);
  };
  const mode = el("label", { className: "mode" }, "Mode", choix(modes, o.mode, { onchange: (e) => {
    changer({ mode: e.target.value, puissance: e.target.value === "manuel" ? o.puissance ?? 3 : null });
    adapter();
  } }));
  adapter();
  return [mode, puissance, ventilation];
}

function dessinerPoele() {
  const p = vue.poele, pl = vue.planning;
  const blocs = [el("h1", {}, "Mon poêle")];

  if (!p) {
    blocs.push(el("p", { className: `bandeau${vue.liaison === "connexion" ? "" : " alerte"}` }, LIAISONS[vue.liaison]));
  } else {
    if (p.alarme) {
      blocs.push(el("div", { className: "bandeau alerte" },
        el("p", {}, `Alarme ${p.libelle}. Le planning ne rallumera pas le poêle tant qu'elle est active.`),
        el("button", { onclick: acquitter }, "Acquitter l'alarme")));
    }
    blocs.push(el("div", { className: "carte" },
      el("div", { className: "releve" },
        el("strong", {}, degres(p.ambiante)),
        el("span", { className: `etat${p.marche ? " chaud" : ""}` }, p.libelle)),
      el("p", { className: "doux" },
        `Demandé : ${degres(p.consigne)}, mode ${nomMode(p.mode)}`),
      vue.en_cours && el("p", { className: "bandeau" }, `Demande en cours : ${decrire(vue.en_cours)}. ${p.allumage ? "Elle sera confirmée à la fin de l'allumage, qui peut durer plusieurs minutes." : "En attente de la réponse du poêle."}`)));
  }

  if (pl) {
    const suite = pl.suivant && pl.prochain
      ? `Prochain changement ${quand(pl.prochain)} : ${decrire(pl.suivant)}.` : "";
    blocs.push(el("div", { className: "carte" },
      el("h2", {}, vue.derogation ? "Commande directe en cours" : `${pl.actuel.libelle} : ${decrire(pl.actuel)}`),
      el("p", { className: "doux" }, vue.derogation ? `Le planning reprend ensuite. ${suite}` : suite)));
  } else {
    blocs.push(el("div", { className: "carte" },
      el("h2", {}, vue.config.actif ? "Aucune plage dans le planning" : "Planning désactivé"),
      el("p", { className: "doux" }, "Le poêle ne suit que vos commandes."),
      el("button", { onclick: () => aller("planning") }, "Ouvrir le planning")));
  }

  if (p) blocs.push(commandeDirecte(p));
  $("#v-poele").replaceChildren(...blocs);
}

function commandeDirecte(p) {
  const demande = vue.en_cours?.marche ? vue.en_cours : {
    temp: p.consigne ?? 20, mode: !p.mode || p.mode === "power" ? "dynamic" : p.mode, puissance: p.puissance, ventilation: null };
  const b = brouillon ?? { temp: Math.min(30, Math.max(5, demande.temp)), mode: demande.mode, puissance: demande.mode === "manuel" ? demande.puissance ?? 3 : null, ventilation: demande.ventilation };
  const modifier = (champs) => { brouillon = Object.assign(b, champs); };
  const affiche = el("output", {}, degres(b.temp));
  const bouger = (d) => () => {
    modifier({ temp: Math.min(30, Math.max(5, b.temp + d)) });
    affiche.textContent = degres(b.temp);
  };
  const envoyer = async (corps, texte) => {
    const garde = brouillon;
    brouillon = null;
    if (!(await agir(api("POST", "commande", corps), texte))) brouillon = garde;
  };
  return el("div", { className: "carte" },
    el("h2", {}, "Commander maintenant"),
    el("div", { className: "ligne" }, "Température",
      el("div", { className: "pas" },
        el("button", { onclick: bouger(-0.5), "aria-label": "Baisser" }, "−"), affiche,
        el("button", { onclick: bouger(0.5), "aria-label": "Monter" }, "+"))),
    champsMode(b, [...MODES, POWER], modifier),
    el("div", { className: "actions" },
      el("button", { className: "principal", disabled: p.alarme, onclick: () => envoyer({ marche: true, ...b }, "Demande envoyée") },
        p.marche ? "Appliquer" : "Allumer"),
      p.marche && el("button", { onclick: () => envoyer({ marche: false }, "Extinction demandée") }, "Éteindre")));
}

function acquitter() {
  confirmer("Acquitter l'alarme ?",
    "Faites-le seulement après avoir regardé le poêle : brasero vidé, réservoir rempli, porte fermée.",
    "Acquitter", () => agir(api("POST", "acquitter"), "Demande envoyée"));
}

function confirmer(titre, texte, action, suite) {
  const d = $("#dialogue");
  d.replaceChildren(el("h2", {}, titre), el("p", {}, texte),
    el("div", { className: "actions" },
      el("button", { className: "principal", onclick: () => { d.close(); suite(); } }, action),
      el("button", { onclick: () => d.close() }, "Annuler")));
  d.showModal();
}

// ------------------------------------------------------------------ planning
function piste(jours, j) {
  const barres = [];
  const ajouter = (p, de, a) => {
    const s = el("span", { title: `${p.debut} – ${p.fin}` }, (a - de) >= 90 ? `${p.temp.toLocaleString("fr-FR")}°` : "");
    s.style.left = `${de / 14.4}%`;
    s.style.width = `${(a - de) / 14.4}%`;
    barres.push(s);
  };
  for (const p of jours[(j + 6) % 7]) if (p.fin < p.debut && p.fin !== "00:00") ajouter(p, 0, minutes(p.fin));
  for (const p of jours[j]) ajouter(p, minutes(p.debut), p.fin <= p.debut ? 1440 : minutes(p.fin));
  const m = new Date();
  if ((m.getDay() + 6) % 7 === j) {
    const i = el("i");
    i.style.left = `${(m.getHours() * 60 + m.getMinutes()) / 14.4}%`;
    barres.push(i);
  }
  return el("div", { className: "piste" }, barres);
}

function dessinerPlanning() {
  const c = vue.config;
  const resume = (j) => c.jours[j].map((p) => `${p.debut} à ${p.fin}, ${degres(p.temp)}`).join(" ; ") || "aucune plage";
  $("#v-planning").replaceChildren(
    el("h1", {}, "Planning"),
    el("div", { className: "carte" },
      el("label", {}, el("strong", {}, "Suivre le planning"),
        el("input", { type: "checkbox", checked: c.actif, onchange: (e) => activer(e.target) })),
      !c.actif && el("p", { className: "doux" }, "Une fois activé, il peut allumer ou éteindre le poêle immédiatement.")),
    el("div", { className: "carte" },
      el("h2", {}, "Touchez un jour pour le modifier"),
      JOURS.map((nom, j) => el("button", { className: "jour", "aria-label": `${nom} : ${resume(j)}`, onclick: () => editerJour(j) },
        nom.slice(0, 3), piste(c.jours, j))),
      el("div", { className: "heures", "aria-hidden": "true" }, ["0 h", "6 h", "12 h", "18 h", "24 h"].map((h) => el("span", {}, h)))),
    formulaireRepli());
}

async function activer(caseACocher) {
  const c = copie(vue.config);
  c.actif = caseACocher.checked;
  if (!(await enregistrer(c, c.actif ? "Planning activé" : "Planning désactivé"))) caseACocher.checked = !c.actif;
}

function champsRepli(repli) {
  const temp = champTemp(repli.temp);
  const bloc = el("label", { hidden: repli.type !== "reduit" }, "Température réduite (°C)", temp);
  const type = choix(REPLIS, repli.type, { onchange: () => (bloc.hidden = type.value !== "reduit") });
  return { type, bloc, lire: () => ({ type: type.value, temp: Number(temp.value) }) };
}

function formulaireRepli() {
  const r = champsRepli(vue.config.hors_plage);
  return el("form", {
    className: "carte",
    onsubmit: (e) => { e.preventDefault(); enregistrer({ ...copie(vue.config), hors_plage: r.lire() }); },
  }, el("h2", {}, "En dehors des plages"), el("label", {}, "Poêle", r.type), r.bloc,
  el("div", { className: "actions" }, el("button", {}, "Enregistrer")));
}

function editerJour(j) {
  const d = $("#dialogue");
  const plages = copie(vue.config.jours[j]);
  const liste = el("div");
  const redessiner = () => {
    liste.replaceChildren(...plages.map((p, i) => el("div", { className: "plage" },
      el("label", {}, "Début", el("input", { type: "time", value: p.debut, required: true, oninput: (e) => (p.debut = e.target.value) })),
      el("label", {}, "Fin", el("input", { type: "time", value: p.fin, required: true, oninput: (e) => (p.fin = e.target.value) })),
      el("label", {}, "Température (°C)", Object.assign(champTemp(p.temp), { oninput: (e) => (p.temp = Number(e.target.value)) })),
      champsMode(p, MODES, (champs) => Object.assign(p, champs)),
      el("button", { type: "button", className: "discret", onclick: () => { plages.splice(i, 1); redessiner(); } }, "Supprimer"))));
    if (!plages.length) liste.append(el("p", { className: "doux" }, "Aucune plage ce jour-là."));
  };
  const ajouter = () => {
    const [debut, fin] = plages.length ? ["17:00", "22:00"] : ["06:30", "08:30"];
    plages.push({ debut, fin, temp: 20, mode: "dynamic", puissance: null, ventilation: null });
    redessiner();
  };
  const copies = JOURS.map((nom, k) => (k === j ? null : [k, el("input", { type: "checkbox" }), nom])).filter(Boolean);
  redessiner();
  d.replaceChildren(el("form", {
    onsubmit: async (e) => {
      e.preventDefault();
      const c = copie(vue.config);
      for (const k of [j, ...copies.filter(([, x]) => x.checked).map(([k]) => k)]) c.jours[k] = copie(plages);
      if (await enregistrer(c)) d.close();
      else erreur.textContent = $("#message").textContent;
    },
  }, el("h1", {}, JOURS[j]), liste,
  el("button", { type: "button", onclick: ajouter }, "Ajouter une plage"),
  el("p", { className: "doux" }, "Une fin plus tôt que le début se termine le lendemain. En mode Manual, le poêle garde sa puissance même si la température est atteinte."),
  el("fieldset", { className: "copie" }, el("legend", {}, "Copier aussi sur"), copies.map(([, x, nom]) => el("label", {}, x, nom.slice(0, 3)))),
  el("p", { id: "erreur-jour", className: "probleme", role: "alert" }),
  el("div", { className: "actions" },
    el("button", { className: "principal" }, "Enregistrer"),
    el("button", { type: "button", onclick: () => d.close() }, "Annuler"))));
  const erreur = $("#erreur-jour");
  d.showModal();
}

// ------------------------------------------------------------------ absence
function dessinerAbsence() {
  const a = vue.config.absence;
  const local = (d) => new Date(d - d.getTimezoneOffset() * 6e4).toISOString().slice(0, 16);
  const passee = a && a.fin <= local(new Date());
  const active = a && !passee;
  const debut = el("input", { type: "datetime-local", value: active ? a.debut : local(new Date()), required: true });
  const fin = el("input", { type: "datetime-local", value: active ? a.fin : "", required: true });
  const r = champsRepli(active ? a : { type: "reduit", temp: 12 });
  $("#v-absence").replaceChildren(...[
    el("h1", {}, "Absence"),
    active && el("p", { className: "bandeau" }, `Absence prévue : départ ${quand(a.debut)}, retour ${quand(a.fin)}.`),
    active && !vue.config.actif && el("p", { className: "bandeau alerte" }, "Le planning est désactivé : cette absence ne sera pas appliquée."),
    el("form", {
      className: "carte",
      onsubmit: (e) => {
        e.preventDefault();
        enregistrer({ ...copie(vue.config), absence: { debut: debut.value, fin: fin.value, ...r.lire() } }, "Absence enregistrée");
      },
    }, el("label", {}, "Départ", debut), el("label", {}, "Retour", fin), el("label", {}, "Poêle", r.type), r.bloc,
    el("p", { className: "doux" }, "Le planning reprend à l'heure du retour. Indiquez une heure un peu avant votre arrivée pour trouver la maison chaude."),
    el("div", { className: "actions" }, el("button", { className: "principal" }, active ? "Modifier" : "Programmer l'absence"),
      active && el("button", { type: "button", onclick: () => enregistrer({ ...copie(vue.config), absence: null }, "Absence annulée") }, "Annuler l'absence")))].filter(Boolean));
}

// ------------------------------------------------------------------ réglages
function dessinerReglages() {
  const c = vue.config;
  const max = champTemp(c.temp_max);
  const eco = choix([["", "Ne pas y toucher"], ["1", "Activé"], ["0", "Désactivé"]], c.eco === null ? "" : c.eco ? "1" : "0");
  $("#v-reglages").replaceChildren(
    el("h1", {}, "Réglages"),
    el("form", {
      className: "carte",
      onsubmit: (e) => {
        e.preventDefault();
        enregistrer({ ...copie(vue.config), temp_max: Number(max.value), eco: eco.value === "" ? null : eco.value === "1" });
      },
    }, el("label", {}, "Température maximale (°C)", max),
    el("p", { className: "doux" }, "Au-delà, les modes Manual et Power repassent en Dynamic."),
    el("label", {}, "Eco Stop", eco),
    el("p", { className: "doux" }, "Activé, le poêle s'éteint quand la température est atteinte et se rallume seul. Désactivé, il reste au ralenti."),
    el("div", { className: "actions" }, el("button", { className: "principal" }, "Enregistrer"))),
    el("div", { className: "carte" }, el("h2", {}, "Journal"),
      vue.journal.length
        ? el("ul", { className: "journal" }, vue.journal.map((l) =>
          el("li", { className: l.probleme ? "probleme" : "" }, el("time", { dateTime: l.quand }, quand(l.quand)), l.texte)))
        : el("p", { className: "doux" }, "Rien pour l'instant.")),
    el("button", { onclick: async () => { await api("POST", "deconnexion").catch(() => {}); montrerConnexion(); } }, "Se déconnecter"));
}

// ------------------------------------------------------------------ navigation
const suivi = creerSuivi({ el, api, degres, dire, racine: $("#v-suivi") });
const DESSINS = { poele: dessinerPoele, planning: dessinerPlanning, suivi: suivi.ouvrir, absence: dessinerAbsence, reglages: dessinerReglages };

function dessiner() {
  $("#demo").hidden = !vue.demo;
  DESSINS[onglet]();
}
function aller(nom) {
  onglet = nom;
  for (const b of document.querySelectorAll("nav button")) {
    if (b.dataset.vue === nom) b.setAttribute("aria-current", "page");
    else b.removeAttribute("aria-current");
  }
  for (const n of Object.keys(DESSINS)) $(`#v-${n}`).hidden = n !== nom;
  scrollTo(0, 0);
  dessiner();
}
function montrerConnexion() {
  $("#appli").hidden = true;
  $("#connexion").hidden = false;
  if ($("#dialogue").open) $("#dialogue").close();
}
async function ouvrir() {
  try {
    vue = await api("GET", "etat");
    $("#connexion").hidden = true;
    $("#appli").hidden = false;
    aller(onglet);
  } catch (e) {
    if (!$("#connexion").hidden) return;
    dire(e.message);
  }
}
async function rafraichir() {
  if (document.hidden || !$("#connexion").hidden) return;
  if (!vue) return ouvrir();
  try {
    vue = await api("GET", "etat");
    if (onglet === "suivi") suivi.actualiser();
    // Ne pas effacer une saisie en cours : seule la page du poêle se redessine.
    if (onglet === "poele" && !["SELECT", "INPUT"].includes(document.activeElement?.tagName)) dessinerPoele();
  } catch (e) {
    dire(e.message);
  }
}

for (const b of document.querySelectorAll("nav button")) b.onclick = () => aller(b.dataset.vue);
$("#f-connexion").onsubmit = async (e) => {
  e.preventDefault();
  try {
    await api("POST", "connexion", { mot_de_passe: $("#mdp").value });
    $("#mdp").value = "";
    await ouvrir();
  } catch (err) {
    dire(err.message);
  }
};
setInterval(rafraichir, 5000);
document.addEventListener("visibilitychange", rafraichir);
ouvrir();
