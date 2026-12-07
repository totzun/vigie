/* Vigie — version statique (GitHub Pages).
   Lit donnees/avis.json et donnees/etat.json ; critères, favoris et notes sont
   gardés dans le navigateur (localStorage). */
"use strict";

const ETAT = { avis: [], parUid: new Map(), etat: {}, deptRegion: {} };
const app = document.getElementById("app");
const LIBELLES_TYPE = { appel: "Appel d'offres", attribution: "Attribution", preinfo: "Pré-information",
  rectificatif: "Rectificatif", autre: "Autre" };
const PROCEDURES = ["concours", "adaptée", "ouvert", "restreint", "négociée", "conception-réalisation", "accord-cadre"];
const MOIS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."];
const PAR_PAGE = 30;

/* ------------------------------------------------------------------ outils */
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const lienSur = (u) => (/^https?:\/\//i.test(u || "") ? u : null);

function normalise(t) {
  if (!t) return "";
  return String(t).replace(/[œŒ]/g, "oe").replace(/[’`]/g, "'").normalize("NFD")
    .replace(/[̀-ͯ]/g, "").toLowerCase().replace(/\s+/g, " ").trim();
}
function contient(texte, terme) {
  const t = normalise(terme);
  if (!t) return false;
  if (t.length <= 4) return new RegExp("\\b" + t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "\\b").test(texte);
  return texte.includes(t);
}
function dateFr(v, heure) {
  if (!v) return "—";
  const d = new Date(v.length <= 10 ? v + "T00:00:00" : v);
  if (isNaN(d)) return esc(v);
  let s = `${d.getDate()} ${MOIS[d.getMonth()]} ${d.getFullYear()}`;
  if (heure && v.length > 10) {
    const h = d.getHours(), m = d.getMinutes();
    if ((h || m) && !(h === 23 && m === 59)) s += ` à ${String(h).padStart(2, "0")} h ${String(m).padStart(2, "0")}`;
  }
  return s;
}
const nombre = (v) => (v == null ? "—" : Math.round(v).toLocaleString("fr-FR"));
function euros(v) {
  if (v == null) return "—";
  return v >= 1e6 ? (v / 1e6).toLocaleString("fr-FR", { maximumFractionDigits: 1 }) + " M€" : nombre(v) + " €";
}
function joursRestants(a) {
  if (!a.date_limite) return null;
  const j = new Date(a.date_limite.slice(0, 10) + "T00:00:00");
  const auj = new Date(); auj.setHours(0, 0, 0, 0);
  return Math.round((j - auj) / 86400000);
}
function libelleSource(s) {
  if (s.startsWith("atexo:")) return "Profil acheteur";
  return { boamp: "BOAMP", ted: "TED / JOUE", decp: "DECP", demo: "Démo" }[s] || s;
}
/* Taux d'honoraires : montant attribué à la MOE ÷ montant des travaux (plausible : 0,5 % à 30 %) */
function taux(a) {
  if (!a.montant || !a.travaux) return null;
  const r = a.montant / a.travaux;
  return r >= 0.005 && r <= 0.3 ? r : null;
}
const eurosExact = (v) => (v == null ? "—" : nombre(v) + " €");
const pourcent = (r) => (r == null ? "—" : (r * 100).toLocaleString("fr-FR", { maximumFractionDigits: 1 }) + " %");
const mediane = (xs) => { if (!xs.length) return null; const s = [...xs].sort((a, b) => a - b); const m = s.length >> 1; return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2; };

/* ------------------------------------------------------------- stockage */
const stock = {
  lire(cle, defaut) { try { const v = localStorage.getItem("vigie." + cle); return v ? JSON.parse(v) : defaut; } catch { return defaut; } },
  ecrire(cle, v) { try { localStorage.setItem("vigie." + cle, JSON.stringify(v)); } catch { /* navigation privée */ } },
};
function criteres() {
  const base = { regions: [], departements: [], mots_cles: [], procedures: [], montant_min: null };
  return { ...base, ...(stock.lire("criteres", null) || ETAT.etat.criteres_alertes || {}) };
}
const favoris = () => stock.lire("favoris", {});

/* ---------------------------------------------------------- correspondance */
function correspondance(a, c) {
  let poses = 0, ok = 0; const detail = [];
  const zones = new Set(c.departements || []);
  (c.regions || []).forEach((r) => (ETAT.etat.regions?.[r] || []).forEach((d) => zones.add(d)));
  if (zones.size) { poses++; if ((a.departements || []).some((d) => zones.has(d))) { ok++; detail.push("zone"); } }
  const texte = normalise([a.titre, a.description, a.categorie].filter(Boolean).join(" "));
  if ((c.mots_cles || []).length) {
    poses++;
    const t = c.mots_cles.filter((m) => contient(texte, m));
    if (t.length) { ok++; detail.push("programme : " + t.join(", ")); }
  }
  if ((c.procedures || []).length) {
    poses++;
    const tp = normalise([a.procedure, a.titre, a.categorie].filter(Boolean).join(" "));
    if (c.procedures.some((p) => contient(tp, p))) { ok++; detail.push("procédure"); }
  }
  if (c.montant_min) { poses++; if (a.montant && a.montant >= c.montant_min) { ok++; detail.push("montant"); } }
  const niveau = poses === 0 ? "aucun" : ok === poses ? "forte" : ok ? "partielle" : "faible";
  return { niveau, ok, poses, detail };
}
function enrichir(a, c, fav) {
  const corr = correspondance(a, c);
  return { ...a, corresp: corr, jours: joursRestants(a), favori: !!fav[a.uid],
    regionsAvis: [...new Set((a.departements || []).map((d) => ETAT.deptRegion[d]).filter(Boolean))] };
}

/* ---------------------------------------------------------------- filtres */
function filtrer(type, f) {
  const c = criteres(), fav = favoris();
  const mots = normalise(f.q || "").split(" ").filter(Boolean);
  const depts = f.dept ? [f.dept] : f.region ? ETAT.etat.regions[f.region] || [] : null;
  const auj = new Date().toISOString().slice(0, 10);
  let res = ETAT.avis.filter((a) => {
    if (a.type !== type || a.doublon_de) return false;
    if (f.source && !(f.source === "atexo" ? a.source.startsWith("atexo:") : a.source === f.source)) return false;
    if (depts && !(a.departements || []).some((d) => depts.includes(d))) return false;
    if (type === "appel") {
      const statut = f.statut || "en_cours", lim = (a.date_limite || "").slice(0, 10);
      if (statut === "en_cours" && lim && lim < auj) return false;
      if (statut === "clos" && (!lim || lim >= auj)) return false;
    }
    if (mots.length) {
      const t = a._txt || (a._txt = normalise([a.titre, a.description, a.acheteur, a.titulaires, a.ville].join(" ")));
      if (!mots.every((m) => t.includes(m))) return false;
    }
    return true;
  }).map((a) => enrichir(a, c, fav));
  if (f.taux === "oui") res = res.filter((a) => taux(a) != null);
  if (f.corresp === "forte") res = res.filter((a) => a.corresp.niveau === "forte");
  if (f.corresp === "oui") res = res.filter((a) => ["forte", "partielle"].includes(a.corresp.niveau));
  const tri = f.tri || (type === "appel" && (f.statut || "en_cours") === "en_cours" ? "limite" : "recent");
  const cmp = {
    limite: (a, b) => (a.date_limite || "9999").localeCompare(b.date_limite || "9999"),
    recent: (a, b) => (b.date_publication || "").localeCompare(a.date_publication || ""),
    montant: (a, b) => (b.montant ?? -1) - (a.montant ?? -1),
    taux: (a, b) => (taux(b) ?? -1) - (taux(a) ?? -1),
  }[tri];
  return res.sort(cmp);
}

/* --------------------------------------------------------------- gabarits */
function ligne(a) {
  const corr = a.corresp.niveau === "forte" ? '<span class="badge forte">Correspond</span>'
    : a.corresp.niveau === "partielle" ? '<span class="badge partielle">Correspondance partielle</span>' : "";
  const delai = a.jours == null ? "—" : a.jours < 0 ? '<span class="badge">Clos</span>'
    : `<span class="badge ${a.jours <= 7 ? "urgent" : "noir"}">J-${a.jours}</span>`;
  const sous = [a.acheteur, a.ville && !(a.acheteur || "").includes(a.ville) ? a.ville : null].filter(Boolean).map(esc).join(" · ");
  const chiffres = a.type === "appel"
    ? `<div><div class="k">Date limite</div><div class="v">${dateFr(a.date_limite)}</div></div><div><div class="k">Délai</div><div class="v">${delai}</div></div>`
    : `<div><div class="k">Montant</div><div class="v">${euros(a.montant)}</div></div>${a.travaux ? `<div><div class="k">Travaux</div><div class="v">${euros(a.travaux)}</div></div>` : ""}${taux(a) != null ? `<div><div class="k">Taux</div><div class="v"><span class="badge partielle">${pourcent(taux(a))}</span></div></div>` : ""}<div><div class="k">Offres</div><div class="v">${nombre(a.offres)}</div></div><div><div class="k">Le</div><div class="v">${dateFr(a.date_publication)}</div></div>`;
  return `<div class="ligne"><div class="corps"><div class="meta">
      <span class="badge source">${esc(libelleSource(a.source))}</span>
      ${a.departements?.length ? `<span>${esc(a.departements.join(", "))}${a.regionsAvis.length ? " · " + esc(a.regionsAvis.join(", ")) : ""}</span>` : ""}
      ${a.procedure ? `<span>· ${esc(a.procedure)}</span>` : ""} ${corr} ${a.favori ? '<span class="badge noir">★ Favori</span>' : ""}
    </div>
    <a class="titre" href="#/avis/${encodeURIComponent(a.uid)}">${esc(a.titre)}</a>
    <div class="sous">${sous}${a.titulaires ? `<br>Lauréat : ${esc(a.titulaires)}` : ""}</div></div>
    <div class="chiffres-ligne">${chiffres}</div></div>`;
}
const listeOuVide = (xs, vide) => xs.length ? xs.map(ligne).join("") : `<p class="vide">${vide}</p>`;
const aCriteres = (c) => ["regions", "departements", "mots_cles", "procedures"].some((k) => (c[k] || []).length) || !!c.montant_min;

/* ------------------------------------------------------------------ pages */
function pageAccueil() {
  const c = criteres(), avec = aCriteres(c);
  const enCours = filtrer("appel", {});
  const semaine = Date.now() - 7 * 86400000;
  const attrib = filtrer("attribution", {});
  const an = new Date(Date.now() - 365 * 86400000).toISOString().slice(0, 10);
  const a12 = attrib.filter((a) => (a.date_publication || "") >= an);
  const pourMoi = (avec ? enCours.filter((a) => a.corresp.niveau === "forte") : enCours).slice(0, 8);
  const bientot = enCours.filter((a) => a.jours != null && a.jours <= 10).slice(0, 6);
  app.innerHTML = `
  <div class="tete"><div><div class="surtitre">Tableau de bord</div><h1>Les marchés de maîtrise d'œuvre, en un coup d'œil.</h1></div>
    <div style="display:flex;gap:10px;flex-wrap:wrap"><a class="btn bleu" href="#/appels?corresp=oui">Mes appels</a><a class="btn" href="#/veille">Régler ma veille</a></div></div>
  <div class="chiffres">
    <div><div class="n">${nombre(enCours.length)}</div><div class="l">appels en cours</div></div>
    <div><div class="n">${nombre(enCours.filter((a) => new Date(a.premiere_vue) >= semaine).length)}</div><div class="l">nouveaux en 7 jours</div></div>
    <div><div class="n">${nombre(a12.length)}</div><div class="l">attributions sur 12 mois</div></div>
    <div><div class="n">${euros(mediane(a12.map((a) => a.montant).filter(Boolean)))}</div><div class="l">montant médian attribué</div></div>
    <div><div class="n">${nombre(mediane(a12.map((a) => a.offres).filter(Boolean)))}</div><div class="l">offres reçues (médiane)</div></div>
    <div><div class="n">${pourcent(mediane(a12.map(taux).filter((x) => x != null)))}</div><div class="l">taux d'honoraires médian</div></div>
  </div>
  <div class="grille">
    <section><h2>${avec ? "Correspond à ma veille" : "Derniers appels en cours"}</h2>
      ${avec ? "" : '<p class="aide">Réglez <a href="#/veille">vos critères</a> pour ne voir ici que ce qui vous concerne.</p>'}
      <div class="liste">${listeOuVide(pourMoi, "Aucun appel pour l'instant.")}</div>
      <p><a href="#/appels${avec ? "?corresp=forte" : ""}">Tous les appels →</a></p></section>
    <section><h2>Clôturent dans les 10 jours</h2><div class="liste">${listeOuVide(bientot, "Rien d'urgent.")}</div>
      <h2 style="margin-top:36px">Dernières attributions</h2><div class="liste">${listeOuVide(attrib.slice(0, 6), "Aucune attribution collectée.")}</div>
      <p><a href="#/attributions">Toutes les attributions →</a></p></section>
  </div>`;
}

function optionsSelect(liste, valeur) {
  return liste.map(([v, l]) => `<option value="${esc(v)}" ${v === valeur ? "selected" : ""}>${esc(l)}</option>`).join("");
}

function pageListe(type, f) {
  const res = filtrer(type, f);
  const page = Math.max(parseInt(f.page || "1", 10) || 1, 1), pages = Math.ceil(res.length / PAR_PAGE);
  const regions = Object.keys(ETAT.etat.regions || {}).map((r) => [r, r]);
  const depts = Object.entries(ETAT.etat.departements || {}).map(([c, n]) => [c, `${c} · ${n}`]);
  const lienPage = (n) => "#/" + (type === "appel" ? "appels" : "attributions") + "?" + new URLSearchParams({ ...f, page: n });
  app.innerHTML = `
  <div class="tete"><div><div class="surtitre">${type === "appel" ? "Appels d'offres" : "Attributions"}</div>
    <h1>${type === "appel" ? "Les consultations ouvertes." : "Qui gagne, à quel prix."}</h1></div>
    <button class="btn" id="export">Exporter en CSV</button></div>
  <form class="filtres" id="filtres">
    <label class="large">Recherche<input type="search" name="q" value="${esc(f.q || "")}" placeholder="école, réhabilitation, Lyon…"></label>
    <label>Région<select name="region"><option value="">Toutes</option>${optionsSelect(regions, f.region)}</select></label>
    <label>Département<select name="dept"><option value="">Tous</option>${optionsSelect(depts, f.dept)}</select></label>
    <label>Source<select name="source"><option value="">Toutes</option>${optionsSelect([["boamp", "BOAMP"], ["ted", "TED / JOUE"], ["decp", "DECP"], ["atexo", "Profils acheteurs"]], f.source)}</select></label>
    ${type === "appel" ? `<label>Statut<select name="statut">${optionsSelect([["en_cours", "En cours"], ["clos", "Clos (60 derniers jours)"], ["tous", "Tous"]], f.statut || "en_cours")}</select></label>` : ""}
    <label>Ma veille<select name="corresp"><option value="">Tout afficher</option>${optionsSelect([["oui", "Au moins un critère"], ["forte", "Tous mes critères"]], f.corresp)}</select></label>
    ${type === "attribution" ? `<label>Taux d'honoraires<select name="taux"><option value="">Tous</option>${optionsSelect([["oui", "Avec taux calculé"]], f.taux)}</select></label>` : ""}
    <label>Tri<select name="tri"><option value="">Par défaut</option>${optionsSelect([["limite", "Date limite"], ["recent", "Plus récents"], ["montant", "Montant"], ...(type === "attribution" ? [["taux", "Taux d'honoraires"]] : [])], f.tri)}</select></label>
    <button class="btn noir" type="submit">Filtrer</button>
  </form>
  <p class="compteur">${nombre(res.length)} résultat${res.length > 1 ? "s" : ""}${type === "attribution" && res.length ? (() => { const t = res.map(taux).filter((x) => x != null); return t.length ? ` · taux d'honoraires médian ${pourcent(mediane(t))} sur ${nombre(t.length)} marché${t.length > 1 ? "s" : ""} où il est calculable` : ""; })() : ""}</p>
  <div class="liste">${listeOuVide(res.slice((page - 1) * PAR_PAGE, page * PAR_PAGE), "Aucun avis ne correspond à ces filtres.")}</div>
  ${pages > 1 ? `<nav class="pages" aria-label="Pages">${page > 1 ? `<a class="btn" href="${lienPage(page - 1)}">← Précédente</a>` : ""}
    <span class="btn" aria-current="page">Page ${page} / ${pages}</span>${page < pages ? `<a class="btn" href="${lienPage(page + 1)}">Suivante →</a>` : ""}</nav>` : '<div style="height:60px"></div>'}`;
  document.getElementById("filtres").addEventListener("submit", (e) => {
    e.preventDefault();
    const p = new URLSearchParams([...new FormData(e.target)].filter(([, v]) => v));
    location.hash = "#/" + (type === "appel" ? "appels" : "attributions") + "?" + p;
  });
  document.getElementById("export").addEventListener("click", () => exporterCsv(res, type));
}

function exporterCsv(res, type) {
  const cols = ["titre", "acheteur", "departements", "procedure", "date_publication", "date_limite", "montant", "travaux", "taux", "offres", "titulaires", "url"];
  res = res.map((a) => ({ ...a, taux: taux(a) != null ? Math.round(taux(a) * 1000) / 10 : "" }));
  const cell = (v) => `"${String(Array.isArray(v) ? v.join(", ") : v ?? "").replace(/"/g, '""')}"`;
  const csv = "﻿" + [cols.join(";"), ...res.map((a) => cols.map((c) => cell(a[c])).join(";"))].join("\n");
  const url = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
  const l = Object.assign(document.createElement("a"), { href: url, download: `vigie-${type}s-${new Date().toISOString().slice(0, 10)}.csv` });
  document.body.appendChild(l); l.click(); l.remove(); URL.revokeObjectURL(url);
}

function blocTaux(a) {
  if (!a.travaux) return "";
  const r = taux(a), lie = a.travaux_source && a.travaux_source !== a.uid ? ETAT.parUid.get(a.travaux_source) : null;
  const origine = a.travaux_source && a.travaux_source !== a.uid
    ? `repris de l'avis lié ${lie ? `<a href="#/avis/${encodeURIComponent(lie.uid)}">« ${esc(lie.titre.slice(0, 80))} »</a>` : `(${esc(a.travaux_source)})`}`
    : /^\[/.test(a.travaux_extrait || "") ? "lu dans le dossier de consultation" : "lu dans cet avis";
  return `<div class="boite bleue" style="margin-top:24px">
    <div class="surtitre" style="margin-bottom:6px">Taux d'honoraires</div>
    ${r != null ? `<p style="margin:0 0 6px;font-size:28px;font-weight:700">${pourcent(r)}</p>
      <p style="margin:0 0 10px" class="mono">${eurosExact(a.montant)} ÷ ${eurosExact(a.travaux)} de travaux</p>`
      : a.type === "attribution" && a.montant ? `<p style="margin:0 0 10px">Montant attribué et montant des travaux trop éloignés pour donner un taux fiable (mission partielle, accord-cadre…).</p>`
      : `<p style="margin:0 0 10px">Montant des travaux : <strong>${eurosExact(a.travaux)}</strong>. Le taux sera calculé quand le marché sera attribué.</p>`}
    <p class="aide" style="margin:0">Montant des travaux ${origine} : « ${esc(a.travaux_extrait || "")} ».<br>
    Taux indicatif : montants HT en général, mission complète ou partielle selon le marché.</p></div>`;
}

function pageAvis(uid) {
  const brut = ETAT.parUid.get(uid);
  if (!brut) { app.innerHTML = '<p class="vide">Avis introuvable (il est peut-être trop ancien pour le site).</p>'; return; }
  const fav = favoris(), a = enrichir(brut, criteres(), fav), note = fav[uid]?.note || "";
  const principal = a.doublon_de || a.uid;
  const autres = ETAT.avis.filter((o) => (o.uid === principal || o.doublon_de === principal) && o.uid !== uid);
  const corr = a.corresp;
  const url = lienSur(a.url);
  app.innerHTML = `
  <div class="tete"><div><div class="surtitre"><a href="#/${a.type === "appel" ? "appels" : "attributions"}">← ${a.type === "appel" ? "Appels d'offres" : "Attributions"}</a></div></div></div>
  <div class="fiche"><article class="principal">
    <div class="bandeau"><span class="mono" style="font-size:12px;text-transform:uppercase;color:var(--gris-2)">${esc(libelleSource(a.source))} · ${esc(LIBELLES_TYPE[a.type] || a.type)}${a.departements?.length ? " · " + esc(a.departements.join(", ")) : ""}</span>
      ${a.type === "appel" && a.jours != null ? (a.jours < 0 ? '<span class="badge">Clos</span>' : `<span class="badge ${a.jours <= 7 ? "urgent" : "noir"}">J-${a.jours}</span>`) : ""}</div>
    <div class="contenu">
      <h1 style="font-size:clamp(24px,3vw,34px);margin-bottom:8px">${esc(a.titre)}</h1>
      <p style="margin:0 0 24px;color:var(--gris)">${[a.acheteur, a.ville].filter(Boolean).map(esc).join(" · ")}</p>
      <dl>
        ${a.type === "appel" ? `<div><dt>Date limite</dt><dd>${dateFr(a.date_limite, true)}</dd></div>` : ""}
        <div><dt>Publication</dt><dd>${dateFr(a.date_publication)}</dd></div>
        <div><dt>Procédure</dt><dd>${esc(a.procedure || "—")}</dd></div>
        <div><dt>${a.type === "attribution" ? "Montant attribué" : "Montant indiqué"}</dt><dd>${euros(a.montant)}</dd></div>
        ${a.type === "attribution" ? `<div><dt>Offres reçues</dt><dd>${nombre(a.offres)}</dd></div>` : ""}
        <div><dt>Montant des travaux</dt><dd>${eurosExact(a.travaux)}</dd></div>
        <div><dt>Lieu</dt><dd>${(a.departements || []).map((d) => `${esc(ETAT.etat.departements?.[d] || d)} (${esc(d)})`).join(", ") || "—"}</dd></div>
        <div><dt>Codes CPV</dt><dd class="mono" style="font-size:15px">${esc((a.cpv || []).join(", ") || "—")}</dd></div>
        <div><dt>Catégorie</dt><dd style="font-size:15px">${esc(a.categorie || "—")}</dd></div>
      </dl>
      ${blocTaux(a)}
      ${a.titulaires ? `<div class="boite" style="margin-top:24px"><div class="surtitre" style="margin-bottom:6px">Lauréat${a.titulaires.includes(";") ? "s" : ""}</div><strong>${esc(a.titulaires)}</strong></div>` : ""}
      ${a.description ? `<div style="margin-top:24px"><div class="surtitre">Description</div><p style="margin:0;white-space:pre-line">${esc(a.description)}</p></div>` : ""}
      <div style="display:flex;gap:10px;flex-wrap:wrap;margin-top:28px">
        ${url ? `<a class="btn bleu" href="${esc(url)}" target="_blank" rel="noopener">Voir l'avis d'origine ↗</a>` : ""}
        <button class="btn" id="fav">${a.favori ? "★ Retirer des favoris" : "☆ Ajouter aux favoris"}</button>
      </div>
    </div></article>
    <aside class="cote">
      <div class="boite ${["forte", "partielle"].includes(corr.niveau) ? "bleue" : ""}"><div class="surtitre">Ma veille</div>
        ${corr.niveau === "aucun" ? '<p style="margin:0">Aucun critère défini. <a href="#/veille">Régler ma veille</a></p>'
          : `<p style="margin:0 0 6px;font-size:20px;font-weight:700">${{ forte: "Correspond à vos critères", partielle: "Correspondance partielle", faible: "Hors de vos critères" }[corr.niveau]}</p>
             <p class="aide" style="margin:0">${corr.ok} critère${corr.ok > 1 ? "s" : ""} sur ${corr.poses}${corr.detail.length ? " : " + esc(corr.detail.join(" · ")) : ""}.<br>Mesure l'adéquation avec vos critères, pas vos chances de gagner.</p>`}</div>
      <div class="boite"><div class="surtitre">Note interne</div>
        <label class="sr" for="note">Note</label><textarea id="note" placeholder="Go / no go, partenaires à contacter…">${esc(note)}</textarea>
        <button class="btn noir" id="enr-note" style="margin-top:10px">Enregistrer</button>
        <p class="aide" style="margin:8px 0 0">Gardée dans ce navigateur uniquement.</p></div>
      ${autres.length ? `<div class="boite"><div class="surtitre">Aussi publié sur</div>${autres.map((o) => `<p style="margin:6px 0"><a href="#/avis/${encodeURIComponent(o.uid)}">${esc(libelleSource(o.source))}</a> — ${dateFr(o.date_publication)}</p>`).join("")}</div>` : ""}
      <div class="boite"><div class="surtitre">Pourquoi cet avis</div><p style="margin:0">${esc(a.raison || "—")}</p></div>
    </aside></div>`;
  document.getElementById("fav").addEventListener("click", () => {
    const f = favoris(); if (f[uid]) delete f[uid]; else f[uid] = { note: "", ajoute: new Date().toISOString() };
    stock.ecrire("favoris", f); pageAvis(uid);
  });
  document.getElementById("enr-note").addEventListener("click", (e) => {
    const f = favoris(); f[uid] = { ...(f[uid] || { ajoute: new Date().toISOString() }), note: document.getElementById("note").value.trim() };
    stock.ecrire("favoris", f); e.target.textContent = "Enregistré ✓";
  });
}

function pageFavoris() {
  const fav = favoris(), c = criteres();
  const res = Object.keys(fav).map((u) => ETAT.parUid.get(u)).filter(Boolean).map((a) => enrichir(a, c, fav))
    .sort((a, b) => (a.date_limite || "9999").localeCompare(b.date_limite || "9999"));
  const perdus = Object.keys(fav).length - res.length;
  app.innerHTML = `<div class="tete"><div><div class="surtitre">Favoris</div><h1>Votre sélection.</h1></div></div>
  <div class="liste" style="margin-bottom:20px">${res.length ? res.map((a) => ligne(a) + (fav[a.uid].note ? `<p class="aide" style="margin:-8px 0 12px">Note : ${esc(fav[a.uid].note)}</p>` : "")).join("")
    : '<p class="vide">Aucun favori. Ouvrez un avis et cliquez sur « Ajouter aux favoris ».</p>'}</div>
  ${perdus > 0 ? `<p class="aide">${perdus} favori${perdus > 1 ? "s" : ""} ancien${perdus > 1 ? "s" : ""} ne figure${perdus > 1 ? "nt" : ""} plus sur le site.</p>` : ""}
  <p class="aide" style="margin-bottom:60px">Favoris et notes sont gardés dans ce navigateur. <button class="btn" id="sauver">Sauvegarder (fichier)</button> <label class="btn" style="cursor:pointer">Restaurer<input type="file" id="restaurer" accept=".json" class="sr"></label></p>`;
  document.getElementById("sauver").addEventListener("click", () => {
    const url = URL.createObjectURL(new Blob([JSON.stringify({ favoris: favoris(), criteres: stock.lire("criteres", null) }, null, 2)], { type: "application/json" }));
    const l = Object.assign(document.createElement("a"), { href: url, download: "vigie-sauvegarde.json" });
    document.body.appendChild(l); l.click(); l.remove();
  });
  document.getElementById("restaurer").addEventListener("change", async (e) => {
    try {
      const d = JSON.parse(await e.target.files[0].text());
      if (d.favoris) stock.ecrire("favoris", { ...favoris(), ...d.favoris });
      if (d.criteres) stock.ecrire("criteres", d.criteres);
      pageFavoris();
    } catch { alert("Fichier illisible."); }
  });
}

function yamlAlertes(c) {
  const l = (xs) => "[" + (xs || []).map((x) => JSON.stringify(x)).join(", ") + "]";
  return `regions: ${l(c.regions)}\ndepartements: ${l(c.departements)}\nmots_cles: ${l(c.mots_cles)}\n` +
    `procedures: ${l(c.procedures)}\nmontant_min: ${c.montant_min || "null"}\n\nalertes: true\nemails: []\n`;
}

function pageVeille(ok) {
  const c = criteres(), depot = ETAT.etat.depot, branche = ETAT.etat.branche || "main";
  const regions = Object.keys(ETAT.etat.regions || {});
  const autres = (c.procedures || []).filter((p) => !PROCEDURES.includes(p));
  app.innerHTML = `
  <div class="tete"><div><div class="surtitre">Ma veille</div><h1>Vos critères. Rien d'autre.</h1></div>
    <p class="chapo">Chaque avis indique combien de vos critères il remplit. Ces réglages sont gardés dans ce navigateur.</p></div>
  ${ok ? '<p class="flash" role="status">Critères enregistrés.</p>' : ""}
  <form id="veille" class="grille" style="padding-top:20px"><div>
    <fieldset class="champ" style="border:0;padding:0;margin:0 0 20px"><legend class="mono" style="font-size:12px;text-transform:uppercase;color:var(--gris-2);margin-bottom:8px">Régions</legend>
      <div class="puces">${regions.map((r) => `<label><input type="checkbox" name="regions" value="${esc(r)}" ${c.regions.includes(r) ? "checked" : ""}> ${esc(r)}</label>`).join("")}</div></fieldset>
    <label class="champ"><span>Départements en plus (codes)</span><input name="departements" value="${esc(c.departements.join(", "))}" placeholder="ex. 33, 40, 64"></label>
    <label class="champ"><span>Montant minimum (€ HT)</span><input name="montant_min" inputmode="numeric" value="${c.montant_min || ""}" placeholder="ex. 100000"></label>
  </div><div>
    <label class="champ"><span>Programmes et mots-clés (un par ligne)</span><textarea name="mots_cles" rows="6" placeholder="scolaire&#10;crèche&#10;logement">${esc(c.mots_cles.join("\n"))}</textarea></label>
    <fieldset class="champ" style="border:0;padding:0;margin:0 0 20px"><legend class="mono" style="font-size:12px;text-transform:uppercase;color:var(--gris-2);margin-bottom:8px">Procédures</legend>
      <div class="puces">${PROCEDURES.map((p) => `<label><input type="checkbox" name="procedures" value="${esc(p)}" ${c.procedures.includes(p) ? "checked" : ""}> ${esc(p)}</label>`).join("")}</div></fieldset>
    <input type="hidden" name="procedures_autres" value="${esc(autres.join(", "))}">
    <button class="btn bleu" type="submit">Enregistrer ma veille</button>
  </div></form>
  <section class="boite" style="margin-bottom:60px">
    <h2>Recevoir les alertes</h2>
    <p class="aide">Les alertes sont envoyées depuis GitHub pour les nouveaux appels qui remplissent <strong>tous</strong> les critères du fichier <span class="mono">config/alertes.yaml</span>. Pour y reprendre vos critères ci-dessus : copiez ce texte, ouvrez le fichier sur GitHub, remplacez son contenu et validez (« Commit changes »).</p>
    <pre class="mono" id="yaml" style="background:var(--papier);padding:14px;white-space:pre-wrap">${esc(yamlAlertes(c))}</pre>
    <div style="display:flex;gap:10px;flex-wrap:wrap">
      <button class="btn noir" id="copier">Copier le texte</button>
      ${depot ? `<a class="btn" href="https://github.com/${esc(depot)}/edit/${esc(branche)}/config/alertes.yaml" target="_blank" rel="noopener">Ouvrir config/alertes.yaml sur GitHub ↗</a>` : ""}
    </div>
  </section>`;
  const liste = (v) => String(v || "").split(/[\n,;]/).map((x) => x.trim()).filter(Boolean);
  document.getElementById("veille").addEventListener("submit", (e) => {
    e.preventDefault();
    const fd = new FormData(e.target), deps = ETAT.etat.departements || {};
    const mini = String(fd.get("montant_min") || "").replace(/[\s€]/g, "");
    stock.ecrire("criteres", {
      regions: fd.getAll("regions"),
      departements: liste(fd.get("departements")).map((d) => d.toUpperCase()).filter((d) => d in deps),
      mots_cles: liste(fd.get("mots_cles")),
      procedures: [...fd.getAll("procedures"), ...liste(fd.get("procedures_autres"))],
      montant_min: /^\d+(\.\d+)?$/.test(mini) ? Number(mini) : null,
    });
    pageVeille(true); window.scrollTo(0, 0);
  });
  document.getElementById("copier").addEventListener("click", async (e) => {
    try { await navigator.clipboard.writeText(document.getElementById("yaml").textContent); e.target.textContent = "Copié ✓"; }
    catch { e.target.textContent = "Sélectionnez le texte puis Ctrl+C"; }
  });
}

function pageSources() {
  const e = ETAT.etat, depot = e.depot;
  const statut = (s) => `<span class="${["ok", "partiel"].includes(s) ? "ok" : s === "erreur" ? "ko" : ""}">${esc(s)}</span>`;
  app.innerHTML = `
  <div class="tete"><div><div class="surtitre">Sources</div><h1>D'où viennent les avis.</h1></div>
    <p class="chapo">Collecte automatique deux fois par jour sur GitHub. Dernière mise à jour du site : ${dateFr(e.mis_a_jour, true)}.</p></div>
  <div class="grille">${(e.sources || []).map((s) => `<section class="boite">
    <div style="display:flex;justify-content:space-between;gap:10px;align-items:baseline;flex-wrap:wrap"><h2 style="margin:0">${esc(s.libelle)}</h2>
      ${s.actif ? '<span class="badge forte">active</span>' : '<span class="badge">désactivée</span>'}</div>
    <p class="aide">${nombre(s.nb_avis)} avis en base. ${s.derniere ? `Dernière collecte le ${dateFr(s.derniere.debut, true)} : ${statut(s.derniere.statut)}, ${nombre(s.derniere.lus)} lus, ${nombre(s.derniere.retenus)} retenus, ${nombre(s.derniere.nouveaux)} nouveaux.` : "Jamais collectée."}</p>
    ${s.derniere?.message ? `<details><summary class="mono" style="cursor:pointer;font-size:13px">Messages</summary><pre>${esc(s.derniere.message)}</pre></details>` : ""}
    ${s.plateformes?.length ? `<p class="aide" style="margin-bottom:0">Plateformes : ${esc(s.plateformes.join(", "))}.</p>` : ""}
  </section>`).join("")}</div>
  <section style="padding-bottom:60px">
    <div style="display:flex;justify-content:space-between;align-items:baseline;flex-wrap:wrap;gap:10px"><h2>Historique des collectes</h2>
      ${depot ? `<a class="btn noir" href="https://github.com/${esc(depot)}/actions" target="_blank" rel="noopener">Lancer une collecte sur GitHub ↗</a>` : ""}</div>
    <div class="defile"><table class="simple"><tr><th>Début</th><th>Source</th><th>Statut</th><th>Lus</th><th>Retenus</th><th>Nouveaux</th><th>Message</th></tr>
    ${(e.historique || []).map((h) => `<tr><td>${dateFr(h.debut, true)}</td><td>${esc(h.source)}</td><td>${statut(h.statut)}</td><td>${nombre(h.lus)}</td><td>${nombre(h.retenus)}</td><td>${nombre(h.nouveaux)}</td><td class="aide">${esc((h.message || "").slice(0, 160))}</td></tr>`).join("")
      || '<tr><td colspan="7" class="vide">Aucune collecte pour l\'instant.</td></tr>'}</table></div>
  </section>`;
}

/* ---------------------------------------------------------------- routeur */
function router() {
  const [chemin, qs] = (location.hash.slice(1) || "/").split("?");
  const f = Object.fromEntries(new URLSearchParams(qs || ""));
  const seg = chemin.split("/").filter(Boolean);
  const page = seg[0] || "accueil";
  document.querySelectorAll("nav.principale a").forEach((a) => {
    const actif = a.dataset.page === page || (page === "avis" && a.dataset.page === "appels");
    a.classList.toggle("actif", actif);
  });
  if (page === "avis") pageAvis(decodeURIComponent(seg.slice(1).join("/")));
  else if (page === "appels") pageListe("appel", f);
  else if (page === "attributions") pageListe("attribution", f);
  else if (page === "favoris") pageFavoris();
  else if (page === "veille") pageVeille(false);
  else if (page === "sources") pageSources();
  else pageAccueil();
  if (page !== "avis") document.title = "Vigie";
}

async function demarrer() {
  try {
    const [avis, etat] = await Promise.all([
      fetch("donnees/avis.json", { cache: "no-cache" }).then((r) => r.json()),
      fetch("donnees/etat.json", { cache: "no-cache" }).then((r) => r.json()),
    ]);
    ETAT.avis = avis; ETAT.etat = etat;
    avis.forEach((a) => ETAT.parUid.set(a.uid, a));
    Object.entries(etat.regions || {}).forEach(([r, ds]) => ds.forEach((d) => (ETAT.deptRegion[d] = r)));
    document.getElementById("maj").textContent = "Mis à jour le " + dateFr(etat.mis_a_jour, true);
  } catch (e) {
    app.innerHTML = '<p class="vide">Données indisponibles pour le moment. La première collecte n\'a peut-être pas encore eu lieu.</p>';
    return;
  }
  window.addEventListener("hashchange", () => { router(); window.scrollTo(0, 0); });
  router();
}
demarrer();
