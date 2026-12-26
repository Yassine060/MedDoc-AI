"use strict";
/* MedDoc AI — front vanilla branché sur l'API REST FastAPI.
   Toutes les données affichées viennent de la base SQL via /api/*. */

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const app = $("#app");

const state = {
  user: null,
  view: "dashboard",
  lang: localStorage.getItem("meddoc-lang") || "fr",
  stats: null,
  documents: [],
  patients: [],
  assignables: [],
  currentDoc: null,
  paraphes: new Set(),
  activeField: null,
  zoom: 100,
  mobileTab: "data",
  signature: JSON.parse(localStorage.getItem("meddoc-paraphe") || "null"),
  searchTimer: null,
  docSearch: "",
};

const MODEL_SIG = [
  "M62 24C50 8 24 16 32 34C39 49 64 48 60 66C56 84 28 82 20 66",
  "M94 16C91 40 86 62 78 86M84 26C108 4 136 20 118 39C111 46 102 48 94 48C128 42 140 68 116 80C98 89 70 85 58 76C98 98 152 90 186 56",
];
if (!state.signature) state.signature = MODEL_SIG;

const I18N = {
  fr: { dashboard: "Tableau de bord", upload: "Importer un scan (OCR)", split: "Vue Scindée",
    patients: "Dossiers Patients (SQL)", search: "Recherche Plein Texte", journal: "Journal Correction_Logs",
    validate: "Valider & Sauvegarder SQL", confirm: "Confirmer Validation Humaine (SQL)",
    waiting: "En attente contrôle humain", validated: "Fiches validées en base SQL" },
  ar: { dashboard: "لوحة القيادة", upload: "استيراد مسح (OCR)", split: "العرض المقسم",
    patients: "ملفات المرضى (SQL)", search: "البحث النصي الكامل", journal: "سجل التصحيحات Correction_Logs",
    validate: "التحقق والحفظ SQL", confirm: "تأكيد التحقق البشري (SQL)",
    waiting: "في انتظار المراجعة البشرية", validated: "ملفات موثقة في قاعدة SQL" },
};
const t = (key) => (I18N[state.lang] && I18N[state.lang][key]) || I18N.fr[key] || key;

function toast(message, actionLabel, actionFn) {
  const box = $("#toasts");
  const el = document.createElement("div");
  el.className = "toast";
  const span = document.createElement("span");
  span.textContent = message;
  el.appendChild(span);
  if (actionLabel && actionFn) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.textContent = actionLabel;
    btn.addEventListener("click", () => { actionFn(); el.remove(); });
    el.appendChild(btn);
  }
  box.appendChild(el);
  setTimeout(() => el.remove(), 6000);
}

async function api(path, options = {}) {
  const res = await fetch(path, {
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  let data = null;
  try { data = await res.json(); } catch { /* réponse non JSON */ }
  if (res.status === 401 && state.user) {
    state.user = null;
    toast("Session expirée : reconnectez-vous (JWT)");
    renderAuth();
    throw new Error("Session expirée");
  }
  if (!res.ok) {
    const detail = (data && (data.detail || data.message)) || `Erreur ${res.status}`;
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return data;
}

const initials = (name) => (name || "?").split(/\s+/).map((w) => w[0]).slice(0, 2).join("").toUpperCase();
const statutBadge = (d) => d.statut === "VALIDE"
  ? '<span class="badge green">✓ VALIDÉ SQL</span>'
  : '<span class="badge amber">EXTRAIT_IA / attente validation humaine</span>';
const SERVICES = ["Laboratoire", "Cardiologie", "Radiologie/Imagerie", "Urgences",
  "Consultation", "Chirurgie", "Maternité", "Autre"];
const PRIORITES = ["Normale", "Urgente", "Critique"];
const COUVERTURES = ["CNSS", "CNOPS", "AMO", "Mutuelle privée", "Sans couverture", "Autre"];
const prioriteBadge = (d) => d.priorite === "Critique"
  ? '<span class="badge red">● Priorité Critique</span>'
  : d.priorite === "Urgente" ? '<span class="badge amber">Priorité Urgente</span>'
  : '<span class="badge navy">Priorité Normale</span>';
const alerteBadge = (d) => (d.alertes_critiques && d.alertes_critiques.length)
  ? `<span class="badge red" title="Valeur hors plage critique définie, à revérifier sur l'original. Pas un diagnostic.">⚠ ${esc(d.alertes_critiques.length)} valeur(s) critique(s) à revérifier</span>` : "";
const langueBadge = (d) => `<span class="badge ${d.langue === "FR" ? "amber" : "teal"}">${esc(d.langue === "FR" ? "FR" : d.langue === "AR" ? "عربي RTL" : "FR_AR")}</span>`;

function gaugeHtml(field) {
  if (field.reference_min == null || field.reference_max == null) return "";
  const value = parseFloat(String(field.valeur_validee).replace(",", "."));
  if (Number.isNaN(value)) return "";
  const min = field.reference_min, max = field.reference_max;
  const lo = min * 0.5, hi = max * 1.5;
  const pct = Math.min(98, Math.max(2, ((value - lo) / (hi - lo)) * 100));
  const ok = value >= min && value <= max;
  return `<div class="small muted">Référence ${esc(String(min).replace(".", ","))} – ${esc(String(max).replace(".", ","))} ${esc(field.unite || "")}
    <strong style="float:inline-end;color:${ok ? "var(--emerald)" : "var(--amber)"}">${esc(field.valeur_validee)} • ${ok ? "Normal" : value > max ? "Élevée" : "Basse"}</strong></div>
    <div class="gauge" role="img" aria-label="Jauge clinique"><i class="${ok ? "ok" : ""}" style="inset-inline-start:${pct}%"></i></div>`;
}

function sigSvg(cls = "", strokes = state.signature) {
  return `<svg class="sig ${cls}" viewBox="0 0 200 100" width="92" height="46" aria-hidden="true">${strokes.map((d) => `<path pathLength="1" d="${esc(d)}"/>`).join("")}</svg>`;
}

/* ============================== AUTH (1A/1B) ============================== */
function renderAuth(mode = "login", error = "") {
  document.documentElement.lang = state.lang;
  document.documentElement.dir = state.lang === "ar" ? "rtl" : "ltr";
  app.innerHTML = `
  <div class="auth-wrap"><div class="auth-shell">
    <div class="auth-top">
      <span class="logo"><span class="mark">+</span>MedDoc&nbsp;<em>AI</em></span>
      <span class="badge teal">E-Santé • GED Clinique &amp; IA</span>
      <span class="spacer"></span>
      <button class="btn small" id="lang-toggle" type="button"><strong>FR (LTR)</strong> | (RTL) عربي</button>
      <span class="small" style="color:var(--emerald);font-weight:700">● Pipeline OCR/NLP Actif (&lt; 1s)</span>
      <span class="btn small" aria-hidden="true">Documentation API REST ↗</span>
    </div>
    <div class="auth-grid">
      <section>
        <span class="pill">Plateforme GED médicale bilingue • Human-in-the-Loop</span>
        <h1 style="margin:18px 0 14px">Passez du dossier papier à la donnée clinique structurée en moins d'une seconde.</h1>
        <p class="muted" style="font-size:17px">Extraction automatique OCR + NLP (Français / Arabe / Anglais), pré-remplissage des constantes médicales et validation humaine obligatoire en vue scindée (US-04).</p>
        <div class="kpi-row">
          <div class="kpi dark"><div class="small">Fiabilité Clinique (US-04)</div>
            <div class="big">100% <span style="font-size:15px">Zéro erreur</span></div>
            <div class="progress" style="margin:12px 0"><i style="width:100%"></i></div>
            <div class="small">Contrôle humain obligatoire</div></div>
          <div class="kpi"><div class="muted small">Recherche Plein Texte</div>
            <div class="big">&lt;0.4s</div><div class="small" style="color:var(--emerald);font-weight:700">● Index SQL FR &amp; عربي</div></div>
          <div class="kpi"><div class="muted small">Traçabilité Médico-Légale</div>
            <div class="big">5 Tables</div><div class="small" style="color:var(--emerald);font-weight:700">● Correction_Logs actif</div></div>
        </div>
        <div class="steps">
          <div><b>01</b><br><strong>Import</strong><br><span class="muted">PDF, JPG, PNG, WebP, TIFF</span></div>
          <div><b>02</b><br><strong>OCR IA</strong><br><span class="muted">Texte FR/AR/EN</span></div>
          <div><b>03</b><br><strong>NLP/LLM</strong><br><span class="muted">Dates &amp; Constantes</span></div>
          <div><b>04</b><br><strong>Vue Scindée</strong><br><span class="muted">Contrôle Humain</span></div>
          <div><b>05</b><br><strong>Base SQL</strong><br><span class="muted">Index + Audit</span></div>
        </div>
        <p class="tech" style="margin-top:18px">LIVRABLE 2 • CONCEPTION LÉGÈRE DU PROJET • GDS 2026–2027</p>
      </section>
      <section class="login-card" aria-label="Portail clinique sécurisé">
        <h2 style="font-size:26px">Portail Clinique Sécurisé</h2>
        <p class="small" style="color:var(--emerald);font-weight:700;margin:6px 0">● JWT + bcrypt Actif</p>
        <p class="tech">Endpoint : POST /api/auth/login<br>Sélectionnez votre profil (Table Users)</p>
        <div class="role-tabs" role="group" aria-label="Profil">
          <button type="button" data-role="secretaire">Secrétaire</button>
          <button type="button" data-role="medecin" aria-pressed="true">Médecin</button>
          <button type="button" data-role="admin">Admin SIH</button>
        </div>
        ${error ? `<div class="error-box" role="alert">${esc(error)}</div>` : ""}
        <form id="auth-form" class="form-grid" style="margin-top:14px">
          ${mode === "register" ? `<div><label class="flabel" for="f-nom">Nom complet (Users.nom_complet)</label>
            <input class="input" id="f-nom" autocomplete="name" required></div>` : ""}
          <div><label class="flabel" for="f-email">Email professionnel (Users.email)</label>
            <input class="input" id="f-email" type="email" autocomplete="username" required
              value="${mode === "login" ? "medecin@meddoc.local" : ""}"></div>
          <div><label class="flabel" for="f-pass">Mot de passe (Users.password_hash • bcrypt)</label>
            <input class="input" id="f-pass" type="password" autocomplete="${mode === "login" ? "current-password" : "new-password"}" required minlength="8">
            ${mode === "register" ? '<p class="tech">10 caractères minimum, majuscule, minuscule, chiffre et caractère spécial.</p>' : ""}</div>
          <label class="small" style="display:flex;gap:10px;align-items:flex-start">
            <input type="checkbox" checked style="width:20px;height:20px;accent-color:var(--emerald)">
            <span><strong>Activer le moteur OCR/NLP Bilingue (FR &amp; Arabe RTL)</strong><br>
            <span class="muted">Détection automatique de la langue du document scanné</span></span></label>
          <button class="btn primary" type="submit" style="min-height:54px;font-size:16px">
            ${mode === "login" ? "Se connecter au Tableau de Bord →" : "Créer le compte et entrer →"}</button>
        </form>
        <p class="small" style="margin:14px 0 0">
          ${mode === "login"
            ? `Pas encore de compte ? <a href="#" id="auth-switch">Inscription (secrétaire / médecin)</a>`
            : `Déjà un compte ? <a href="#" id="auth-switch">Se connecter</a>`}
        </p>
        <div class="ok-box" style="margin-top:16px">
          <strong>VOS DROITS • PROFIL MÉDECIN</strong><br>
          ✓ Recherche plein texte (&lt;1s) : mot-clé, date, langue FR/AR<br>
          ✓ Consultation du scan original vs fiche IA<br>
          ✓ Rectification / validation finale avec journal d'audit SQL
        </div>
        ${["localhost", "127.0.0.1"].includes(location.hostname) ? `<p class="tech" style="margin-top:14px">Comptes démo (après seed) : medecin@meddoc.local, secretaire@meddoc.local, admin@meddoc.local — mot de passe MedDoc2026! (à changer).</p>` : ""}
      </section>
    </div>
    <div class="auth-foot">
      <span>MedDoc AI — Filière Génie Digital en Santé (GDS 2026-2027)</span>
      <span style="color:var(--emerald);font-weight:600">Données structurées. Décisions humaines.</span>
    </div>
  </div></div>`;

  let role = "medecin";
  $$(".role-tabs button").forEach((btn) => btn.addEventListener("click", () => {
    role = btn.dataset.role;
    $$(".role-tabs button").forEach((b) => b.removeAttribute("aria-pressed"));
    btn.setAttribute("aria-pressed", "true");
    const email = $("#f-email");
    if (mode === "login") email.value = `${role}@meddoc.local`;
  }));
  $("#lang-toggle").addEventListener("click", () => {
    state.lang = state.lang === "fr" ? "ar" : "fr";
    localStorage.setItem("meddoc-lang", state.lang);
    renderAuth(mode);
  });
  $("#auth-switch").addEventListener("click", (e) => {
    e.preventDefault();
    renderAuth(mode === "login" ? "register" : "login");
  });
  $("#auth-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const email = $("#f-email").value.trim();
    const password = $("#f-pass").value;
    try {
      const data = mode === "login"
        ? await api("/api/auth/login", { method: "POST", body: JSON.stringify({ email, password }) })
        : await api("/api/auth/register", {
            method: "POST",
            body: JSON.stringify({
              nom_complet: $("#f-nom").value.trim(), email, password,
              role: role === "admin" ? "medecin" : role,
            }),
          });
      state.user = data.user;
      toast(`Bienvenue, ${state.user.nom_complet} (${state.user.role})`);
      await loadShellData();
      renderApp("dashboard");
    } catch (err) {
      renderAuth(mode, err.message);
    }
  });
}

/* ============================== COQUE ============================== */
async function loadShellData() {
  const [stats, docs, patients, assignables] = await Promise.all([
    api("/api/stats"),
    api("/api/documents/search"),
    api("/api/patients"),
    api("/api/users/assignables"),
  ]);
  state.stats = stats;
  state.documents = docs.documents;
  state.patients = patients.patients;
  state.assignables = assignables.users;
}

const NAV = [
  ["dashboard", "▦", "dashboard"],
  ["upload", "⛶", "upload"],
  ["verify", "▥", "split"],
  ["patients", "🗂", "patients"],
  ["search", "⌕", "search"],
  ["journal", "↺", "journal"],
];

function shellHtml(content) {
  const waiting = state.documents.filter((d) => d.statut !== "VALIDE").length;
  const isAdmin = state.user.role === "admin";
  return `
  <div class="shell">
    <aside class="sidebar">
      <span class="logo"><span class="mark">+</span>MedDoc&nbsp;<em>AI</em></span>
      <div class="section">Espace Praticien • GDS</div>
      ${NAV.map(([view, icon, key]) => `
        <button class="nav-item ${state.view === view ? "active" : ""}" data-nav="${view}" type="button">
          <span aria-hidden="true">${icon}</span>${esc(t(key))}
          ${view === "verify" && waiting ? `<span class="count">${waiting}</span>` : ""}
        </button>`).join("")}
      <button class="nav-item" data-nav="export" type="button"><span aria-hidden="true">⇩</span>Export JSON/SIH</button>
      <div class="side-note"><strong>🛡 Validation humaine obligatoire avant SQL</strong>
        <span class="small">Audit Immuable Actif</span></div>
      <div class="section">Administration</div>
      ${isAdmin ? `<button class="nav-item ${state.view === "admin" ? "active" : ""}" data-nav="admin" type="button"><span aria-hidden="true">⚙</span>Paramètres RBAC</button>
      <button class="nav-item ${state.view === "admin" ? "active" : ""}" data-nav="admin" type="button"><span aria-hidden="true">🛡</span>Audit Médico-Légal</button>` : ""}
      <button class="nav-item" id="change-password" type="button"><span aria-hidden="true">🔑</span>Mon mot de passe</button>
      <button class="nav-item" id="logout" type="button"><span aria-hidden="true">⇥</span>Déconnexion JWT</button>
      <div class="side-foot">MEDDOC AI • LIVRABLE 2<br>GDS 2026–2027</div>
    </aside>
    <main class="main">${content}</main>
  </div>
  <nav class="bottom-nav" aria-label="Navigation mobile">
    ${[["dashboard", "⌂", "Accueil"], ["upload", "⛶", "Scan OCR"], ["verify", "▥", `Vue Scindée${waiting ? ` (${waiting})` : ""}`],
       ["search", "⌕", "Recherche"], ["patients", "◉", "Patients"]]
      .map(([view, icon, label]) => `
        <button data-nav="${view}" type="button" class="${state.view === view ? "active" : ""}">
          <span aria-hidden="true" style="font-size:19px">${icon}</span>${esc(label)}</button>`).join("")}
  </nav>`;
}

function bindShell() {
  $$("[data-nav]").forEach((btn) => btn.addEventListener("click", () => {
    const view = btn.dataset.nav;
    if (view === "export") {
      toast("Ouvrez un document puis « Export JSON SIH » pour télécharger son export");
      renderApp("search");
      return;
    }
    renderApp(view);
  }));
  const changePassword = $("#change-password");
  if (changePassword) changePassword.addEventListener("click", () => {
    const ancien = prompt("Ancien mot de passe :");
    if (ancien === null) return;
    const nouveau = prompt("Nouveau mot de passe (10 caractères, majuscule, minuscule, chiffre, spécial) :");
    if (nouveau === null) return;
    api("/api/auth/change-password", {
      method: "POST",
      body: JSON.stringify({ ancien_mot_de_passe: ancien, nouveau_mot_de_passe: nouveau }),
    }).then(() => toast("Mot de passe changé ; vos autres sessions sont révoquées"))
      .catch((err) => toast(err.message));
  });
  const logout = $("#logout");
  if (logout) logout.addEventListener("click", async () => {
    await api("/api/auth/logout", { method: "POST" }).catch(() => {});
    state.user = null;
    renderAuth();
  });
}

function topbarHtml() {
  return `
  <div class="topbar">
    <form class="searchbox" id="top-search" role="search">
      <span aria-hidden="true">⌕</span>
      <input id="top-q" type="search" placeholder="Rechercher mot-clé, patient, date (&lt;1s)… ex: Glycémie, بناني" aria-label="Recherche plein texte">
      <span class="badge green num">0.18s</span><span class="tech">⌘K</span>
    </form>
    <button class="btn primary" data-nav="upload" type="button">+ Importer Scan (OCR)</button>
    <button class="btn small" id="lang-toggle" type="button"><strong>FR</strong> | عربي</button>
    <span class="avatar" aria-hidden="true">${esc(initials(state.user.nom_complet))}</span>
    <span><strong>${esc(state.user.nom_complet)}</strong><br>
      <span class="small muted">${esc(state.user.role)}</span></span>
  </div>`;
}

function bindTopbar() {
  const form = $("#top-search");
  if (form) form.addEventListener("submit", (e) => {
    e.preventDefault();
    state.pendingSearch = $("#top-q").value;
    renderApp("search");
  });
  const lang = $("#lang-toggle");
  if (lang) lang.addEventListener("click", () => {
    state.lang = state.lang === "fr" ? "ar" : "fr";
    localStorage.setItem("meddoc-lang", state.lang);
    renderApp(state.view);
  });
}

async function renderApp(view) {
  state.view = view;
  document.documentElement.lang = state.lang;
  document.documentElement.dir = state.lang === "ar" ? "rtl" : "ltr";
  app.innerHTML = shellHtml(`${topbarHtml()}<div class="skeleton" aria-label="Chargement"></div>`);
  bindShell(); bindTopbar();
  try {
    await loadShellData();
    const views = {
      dashboard: viewDashboard, patients: viewPatients, upload: viewUpload,
      verify: viewVerify, search: viewSearch, journal: viewJournal, admin: viewAdmin,
    };
    const content = await (views[view] || viewDashboard)();
    app.innerHTML = shellHtml(topbarHtml() + content);
    bindShell(); bindTopbar();
    const binders = {
      dashboard: bindDashboard, patients: bindPatients, upload: bindUpload,
      verify: bindVerify, search: bindSearch, admin: bindAdmin,
    };
    if (binders[view]) binders[view]();
  } catch (err) {
    if (state.user) {
      app.innerHTML = shellHtml(`${topbarHtml()}<div class="error-box" role="alert">${esc(err.message)}</div>`);
      bindShell(); bindTopbar();
    }
  }
}

/* ============================== DASHBOARD (2A/2B) ============================== */
function docRowHtml(d) {
  const mainField = d.resume || "";
  return `
  <article class="doc-row">
    <span class="doc-icon ${d.statut === "VALIDE" ? "green" : ""}" aria-hidden="true">🗎</span>
    <div>
      <strong>${esc(d.titre)}</strong> ${langueBadge(d)} ${prioriteBadge(d)} ${alerteBadge(d)}
      <div class="small muted">${esc(d.code)} • ${esc(d.patient ? `${d.patient.prenom} ${d.patient.nom} • ${d.patient.num_dossier}${d.patient.cin ? ` • CIN ${d.patient.cin}` : ""}` : "Sans patient")} • ${esc(d.service || "Autre")} • ${esc(d.categorie)} • ${esc(d.date_document || "")}</div>
      <div class="small muted">${d.statut !== "VALIDE" && d.attente ? `⏳ ${esc(d.attente.libelle)}` : ""}${d.assigne_a ? ` • Assigné à ${esc(d.assigne_a)}` : ""}${d.source ? ` • ${esc(d.source)}` : ""}</div>
      <div class="small muted">${esc(mainField)}</div>
      <div class="progress" style="margin-top:8px" role="img" aria-label="Confiance OCR ${esc(d.confiance_globale)} pour cent">
        <i style="width:${Math.min(100, d.confiance_globale)}%"></i></div>
      <div class="tech">Confiance OCR globale ${esc(d.confiance_globale)}% • paraphes ${esc(d.nb_paraphes)}/${esc(d.nb_champs)}</div>
    </div>
    <div class="doc-action" style="text-align:end">
      ${statutBadge(d)}<br>
      <button class="btn ${d.statut === "VALIDE" ? "" : "navy"} small" data-open-doc="${d.id}" type="button" style="margin-top:10px">
        ${d.statut === "VALIDE" ? "Consulter" : "Ouvrir Vue Scindée ↗"}</button>
    </div>
  </article>`;
}

function bindDocRows(root = document) {
  $$("[data-open-doc]", root).forEach((btn) => btn.addEventListener("click", () => {
    state.pendingDocId = Number(btn.dataset.openDoc);
    renderApp("verify");
  }));
}

/* --- Graphiques SVG/CSS du tableau de bord --- */
function donutHtml(pctRaw) {
  const pct = Math.max(0, Math.min(100, Number(pctRaw) || 0));
  const r = 54;
  const circonference = 2 * Math.PI * r;
  const arc = (pct / 100) * circonference;
  const label = Number.isInteger(pct) ? pct : pct.toFixed(1);
  return `<svg class="donut" viewBox="0 0 140 140" role="img" aria-label="Précision de l'IA : ${esc(label)} pour cent">
    <circle class="donut-track" cx="70" cy="70" r="${r}"/>
    <circle class="donut-arc" cx="70" cy="70" r="${r}"
      stroke-dasharray="${arc.toFixed(2)} ${(circonference - arc).toFixed(2)}"
      transform="rotate(-90 70 70)"/>
    <text class="donut-num" x="70" y="70">${esc(label)}%</text>
    <text class="donut-cap" x="70" y="90">précision IA</text>
  </svg>`;
}

function courbeScansHtml(points) {
  const pts = Array.isArray(points) ? points : [];
  if (!pts.length) return `<div class="empty">Aucune donnée de scan.</div>`;
  const w = 440, h = 190, padL = 30, padR = 16, padT = 18, padB = 34;
  const innerW = w - padL - padR, innerH = h - padT - padB;
  const valeurs = pts.map((p) => Number(p.count) || 0);
  const maxReel = Math.max(0, ...valeurs);
  const max = Math.max(1, maxReel);
  const x = (i) => (pts.length <= 1 ? padL + innerW / 2 : padL + (i / (pts.length - 1)) * innerW);
  const y = (v) => padT + innerH - (v / max) * innerH;
  const coords = valeurs.map((v, i) => [x(i), y(v)]);
  const ligne = coords.map((c, i) => `${i ? "L" : "M"}${c[0].toFixed(1)} ${c[1].toFixed(1)}`).join(" ");
  const aire = `${ligne} L${coords[coords.length - 1][0].toFixed(1)} ${padT + innerH} L${coords[0][0].toFixed(1)} ${padT + innerH} Z`;
  const pointsSvg = pts.map((p, i) => {
    const [cx, cy] = coords[i];
    const pic = maxReel > 0 && valeurs[i] === maxReel;
    return `<circle cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="${pic ? 6 : 4}" class="${pic ? "courbe-pic" : "courbe-pt"}"><title>${esc(p.label)} : ${esc(valeurs[i])} scan(s)</title></circle>`;
  }).join("");
  const labelsSvg = pts.map((p, i) =>
    `<text x="${x(i).toFixed(1)}" y="${h - 10}" class="courbe-lbl" text-anchor="middle">${esc(p.label)}</text>`).join("");
  const pics = pts.filter((p, i) => maxReel > 0 && valeurs[i] === maxReel);
  const notePic = maxReel > 0
    ? `<span>Jour le plus actif : <strong>${esc(pics.map((p) => p.label).join(", "))}</strong> — ${esc(maxReel)} scan(s)</span>`
    : `<span>Aucun scan enregistré sur les 7 derniers jours.</span>`;
  return `<svg class="courbe" viewBox="0 0 ${w} ${h}" role="img" aria-label="Nombre de fichiers scannés par jour sur les 7 derniers jours">
      <defs><linearGradient id="courbe-fill" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0%" stop-color="#1AA384" stop-opacity=".30"/>
        <stop offset="100%" stop-color="#1AA384" stop-opacity="0"/>
      </linearGradient></defs>
      <line x1="${padL}" y1="${padT + innerH}" x2="${padL + innerW}" y2="${padT + innerH}" class="courbe-axe"/>
      <text x="${padL - 8}" y="${padT + innerH + 4}" class="courbe-grad" text-anchor="end">0</text>
      ${maxReel > 0 ? `<text x="${padL - 8}" y="${padT + 4}" class="courbe-grad" text-anchor="end">${esc(maxReel)}</text>` : ""}
      <path d="${aire}" fill="url(#courbe-fill)"/>
      <path d="${ligne}" class="courbe-ligne"/>
      ${pointsSvg}${labelsSvg}
    </svg>
    <p class="chart-note">${notePic}</p>`;
}

/* Échelle entière « ronde » pour l'axe Y (max 4 graduations). */
function echelleAxe(valeurMax) {
  const candidats = [1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000];
  const pas = candidats.find((p) => Math.ceil(Math.max(1, valeurMax) / p) <= 4) || Math.ceil(Math.max(1, valeurMax) / 4);
  return { max: Math.max(pas, Math.ceil(Math.max(1, valeurMax) / pas) * pas), pas };
}

/* Histogramme SVG façon diagramme en colonnes : axes + graduations, barres
   accolées sur l'axe, noms des catégories et nombres en bas. */
function colonnesSvg(items, ariaLabel) {
  const w = 460, h = 220, padL = 48, padR = 14, padT = 14, padB = 54;
  const innerW = w - padL - padR, innerH = h - padT - padB;
  const valeurs = items.map((it) => Number(it.value) || 0);
  const { max, pas } = echelleAxe(Math.max(0, ...valeurs));
  const n = Math.max(1, items.length);
  const slot = innerW / n;
  const largeurBarre = n <= 2 ? slot * 0.3 : slot * 0.5;
  const y = (v) => padT + innerH - (v / max) * innerH;
  const x0 = padL, x1 = padL + innerW, yBas = padT + innerH;
  let graduations = "";
  for (let v = 0; v <= max + 1e-9; v += pas) {
    const yy = y(v).toFixed(1);
    graduations += `<line x1="${(x0 - 6).toFixed(1)}" y1="${yy}" x2="${x0}" y2="${yy}" class="chart-axis"/>`;
    graduations += `<text x="${(x0 - 10).toFixed(1)}" y="${(Number(yy) + 4).toFixed(1)}" class="chart-tick" text-anchor="end">${esc(v)}</text>`;
  }
  const barres = items.map((it, i) => {
    const v = Number(it.value) || 0;
    const cx = x0 + slot * i + slot / 2;
    const bh = Math.max(0, (v / max) * innerH);
    const by = yBas - bh;
    const bx = cx - largeurBarre / 2;
    return `<g>
      <rect x="${bx.toFixed(1)}" y="${by.toFixed(1)}" width="${largeurBarre.toFixed(1)}" height="${bh.toFixed(1)}" fill="${it.color}"><title>${esc(it.label)} : ${esc(v)}</title></rect>
      <line x1="${cx.toFixed(1)}" y1="${yBas}" x2="${cx.toFixed(1)}" y2="${(yBas + 6).toFixed(1)}" class="chart-axis"/>
      <text x="${cx.toFixed(1)}" y="${h - 26}" text-anchor="middle" class="chart-cat">${esc(it.label)}</text>
      <text x="${cx.toFixed(1)}" y="${h - 8}" text-anchor="middle" class="chart-val">${esc(v)}</text>
    </g>`;
  }).join("");
  const yMilieu = padT + innerH / 2;
  return `<svg class="barchart" viewBox="0 0 ${w} ${h}" role="img" aria-label="${esc(ariaLabel)}">
    <text x="14" y="${yMilieu}" text-anchor="middle" class="chart-ylabel" transform="rotate(-90 14 ${yMilieu})">Nombre</text>
    <line x1="${x0}" y1="${padT}" x2="${x0}" y2="${yBas}" class="chart-axis"/>
    <line x1="${x0}" y1="${yBas}" x2="${x1}" y2="${yBas}" class="chart-axis"/>
    ${graduations}${barres}
  </svg>`;
}

function barresIaHtml(champs) {
  const c = champs || {};
  const vrais = Number(c.ia_vrais) || 0;
  const faux = Number(c.ia_faux) || 0;
  const total = Number(c.total) || 0;
  const items = [
    { label: "Vrai", value: vrais, color: "#00BA38" },
    { label: "Faux", value: faux, color: "#F8766D" },
  ];
  return `${colonnesSvg(items, `${vrais} champ(s) vrai(s) et ${faux} champ(s) faux`)}
    <p class="chart-note">${esc(total)} champ(s) scanné(s) au total • erreurs corrigées par validation humaine</p>`;
}

function histogrammeHtml(types) {
  const data = types || {};
  const cles = ["Critique", "Urgente", "Normale", "Laboratoire", "Consultation", "Urgences"];
  const couleurs = {
    Critique: "#F8766D", Urgente: "#D89000", Normale: "#7CAE00",
    Laboratoire: "#00BFC4", Consultation: "#00A9E0", Urgences: "#9590FF",
  };
  const items = cles.map((k) => ({ label: k, value: Number(data[k]) || 0, color: couleurs[k] }));
  return colonnesSvg(items, "Histogramme des documents par type");
}

async function viewDashboard() {
  const s = state.stats;
  const q = s.quota_jour || { scannes: 0, controles: 0, en_attente: 0 };
  const scannesJour = Number(q.scannes) || 0;
  const controlesJour = Number(q.controles) || 0;
  const attenteJour = Number(q.en_attente) || 0;
  const pctControles = scannesJour ? Math.round((controlesJour / scannesJour) * 100) : 0;
  const pctAttente = scannesJour ? Math.max(0, 100 - pctControles) : 0;
  return `
  <div class="dash-zoom">
  <div class="page-head">
    <div><h1>Bonjour, ${esc(state.user.nom_complet)}</h1></div>
  </div>
  ${s.nb_alertes_critiques ? `<section class="alert-card" role="alert">
      <strong>⚠ ${esc(s.nb_alertes_critiques)} valeur(s) hors plage critique en attente de relecture</strong>
      <span class="small"> — à revérifier sur l'original par le professionnel. Ce n'est pas un diagnostic.</span>
      <div style="margin-top:10px;display:grid;gap:8px">
      ${s.alertes_critiques.slice(0, 5).map((a) => `<div>
        <button class="btn small" data-open-doc="${a.document_id}" type="button">${esc(a.code)}</button>
        <strong>${esc(a.libelle)} : ${esc(a.valeur)}</strong>
        <span class="small muted">${esc(a.service)} • Priorité ${esc(a.priorite)}</span></div>`).join("")}
      </div></section>` : ""}
  <div class="dash-charts">
    <section class="card chart-card donut-card" aria-label="Précision de l'IA">
      <h2 class="chart-title">Précision de l'IA</h2>
      ${donutHtml(s.precision_moyenne)}
      <p class="chart-note" style="text-align:center">Confiance moyenne OCR/NLP • ${esc(s.total_documents)} document(s)</p>
    </section>
    <section class="card chart-card" aria-label="Fichiers scannés par jour">
      <h2 class="chart-title">Fichiers scannés par jour</h2>
      ${courbeScansHtml(s.scans_par_jour)}
    </section>
    <section class="card chart-card" aria-label="Champs scannés par l'IA">
      <h2 class="chart-title">Champs scannés par l'IA</h2>
      ${barresIaHtml(s.champs)}
    </section>
  </div>
  <div class="dash-mid">
    <section class="quota" aria-label="Quota de validation">
      <div style="display:flex;justify-content:space-between;gap:10px"><strong>Quota de validation médicale du jour</strong><span aria-hidden="true">🛡</span></div>
      <div class="big" style="margin:20px 0 4px">${esc(scannesJour)} <span style="font-size:24px;opacity:.82">dossier(s) scanné(s) aujourd'hui</span></div>
      <div class="quota-bar" role="img" aria-label="${esc(controlesJour)} contrôlé(s) et ${esc(attenteJour)} en attente aujourd'hui">
        <i class="done" style="width:${pctControles}%"></i><i class="wait" style="width:${pctAttente}%"></i>
      </div>
      <div style="display:flex;justify-content:space-between;gap:8px;margin-top:8px" class="small">
        <span>✓ ${esc(controlesJour)} contrôlé(s)</span>
        <span>${attenteJour ? `⏳ ${esc(attenteJour)} en attente` : (scannesJour ? "À jour" : "Aucun scan aujourd'hui")}</span>
      </div>
      <p class="small" style="margin:14px 0 0;opacity:.9">${attenteJour
        ? "Des documents scannés aujourd'hui restent en attente de contrôle."
        : (scannesJour ? "Tous les dossiers scannés aujourd'hui sont contrôlés." : "Aucun dossier scanné aujourd'hui pour le moment.")} Vérification humaine obligatoire avant indexation SQL.</p>
      <button class="btn" data-nav="upload" type="button" style="margin-top:16px">+ Importer Scan</button>
    </section>
    <section class="card chart-card" aria-label="Histogramme des documents par type">
      <h2 class="chart-title">Répartition des documents par type</h2>
      ${histogrammeHtml(s.histogramme_types)}
    </section>
  </div>
  <section class="card" aria-label="Flux documentaire">
    <div style="display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap">
      <h2 style="font-size:20px">Flux Documentaire Patient &amp; Constantes Détectées</h2>
      <span class="muted small">${esc(s.total_documents)} documents indexés • ${esc(s.patients)} patients</span></div>
    <div class="filters" role="group" aria-label="Filtres rapides">
      <button class="chip" data-dash-filter="" aria-pressed="true" type="button">Tous ${esc(s.total_documents)}</button>
      <button class="chip" data-dash-filter="EXTRAIT_IA" type="button">À vérifier IA ${esc(s.en_attente)}</button>
      <button class="chip" data-dash-filter="VALIDE" type="button">Validés SQL ${esc(s.fiches_validees)}</button>
      <button class="chip" data-dash-filter="AR" type="button">Bilingue عربي ${esc(s.docs_arabes)}</button>
      <button class="chip" data-dash-filter="P:Critique" type="button">Critique ${esc(s.par_priorite.Critique)}</button>
      <button class="chip" data-dash-filter="P:Urgente" type="button">Urgente ${esc(s.par_priorite.Urgente)}</button>
    </div>
    <div id="dash-docs">
      ${state.documents.length ? state.documents.map(docRowHtml).join("")
        : `<div class="empty">Aucun document stocké pour l'instant.<br>Importez un scan pour commencer (POST /api/documents/upload).</div>`}
    </div>
    <p class="tech">${esc(s.total_documents)} documents stockés en base SQL + fichiers dans data/uploads • traçabilité SQL à chaque étape.</p>
  </section>
  </div>`;
}

function bindDashboard() {
  bindDocRows();
  $$("[data-dash-filter]").forEach((chip) => chip.addEventListener("click", () => {
    $$("[data-dash-filter]").forEach((c) => c.removeAttribute("aria-pressed"));
    chip.setAttribute("aria-pressed", "true");
    const f = chip.dataset.dashFilter;
    const docs = state.documents.filter((d) =>
      !f || d.statut === f || (f === "AR" && d.langue !== "FR")
      || (f.startsWith("P:") && d.priorite === f.slice(2) && d.statut !== "VALIDE"));
    $("#dash-docs").innerHTML = docs.length ? docs.map(docRowHtml).join("")
      : `<div class="empty">Aucun document dans ce filtre.</div>`;
    bindDocRows($("#dash-docs"));
  }));
}

/* ============================== PATIENTS ============================== */
async function viewPatients() {
  return `
  <div class="page-head"><div><h1>Dossiers Patients (SQL)</h1>
    <p class="muted" style="margin:6px 0 0">Table Patients • CIN, téléphone marocain, ville et couverture (CNSS, CNOPS, AMO…) • recherche par CIN, téléphone ou numéro de dossier.</p></div></div>
  <div class="grid-2">
    <section class="card"><h2 style="font-size:19px;margin-bottom:14px">Nouveau patient</h2>
      <form id="patient-form" class="form-grid">
        <div><label class="flabel" for="p-nom">Nom</label><input class="input" id="p-nom" required></div>
        <div><label class="flabel" for="p-prenom">Prénom</label><input class="input" id="p-prenom"></div>
        <div><label class="flabel" for="p-cin">CIN (carte d'identité nationale)</label>
          <input class="input" id="p-cin" placeholder="Ex : BK482913" autocomplete="off">
          <p class="tech">Unique : un doublon de CIN est refusé et le dossier existant est proposé.</p></div>
        <div><label class="flabel" for="p-naissance">Date de naissance</label>
          <input class="input" id="p-naissance" placeholder="JJ/MM/AAAA"></div>
        <div><label class="flabel" for="p-tel">Téléphone marocain</label>
          <input class="input" id="p-tel" placeholder="06 12 34 56 78" inputmode="tel"></div>
        <div><label class="flabel" for="p-ville">Ville</label>
          <input class="input" id="p-ville" placeholder="Casablanca, Rabat, Agadir…"></div>
        <div><label class="flabel" for="p-couverture">Organisme de couverture</label>
          <select class="input" id="p-couverture">
            <option value="">— Non renseigné —</option>
            ${COUVERTURES.map((c) => `<option>${esc(c)}</option>`).join("")}
          </select></div>
        <div><label class="flabel" for="p-affiliation">Numéro d'affiliation</label>
          <input class="input" id="p-affiliation" placeholder="N° CNSS / CNOPS / AMO"></div>
        <div id="patient-error"></div>
        <button class="btn primary" type="submit">Créer le dossier patient</button>
        <p class="tech">POST /api/patients — numéro de dossier automatique PAT-AAAA-NNNN. Même nom + même date de naissance = avertissement de doublon possible.</p>
      </form></section>
    <section class="card"><h2 style="font-size:19px;margin-bottom:14px">Patients stockés (${esc(state.patients.length)})</h2>
      <form id="patient-search" style="display:flex;gap:10px;margin-bottom:14px">
        <input class="input" id="patient-q" type="search" placeholder="Rechercher CIN, téléphone, dossier, nom…" aria-label="Recherche patient">
        <button class="btn" type="submit">Chercher</button>
      </form>
      <div id="patient-list">${patientTableHtml(state.patients)}</div>
      <div id="patient-detail" style="margin-top:16px"></div>
    </section>
  </div>`;
}

function patientTableHtml(patients) {
  if (!patients.length) return `<div class="empty">Aucun patient ne correspond.</div>`;
  return `<div class="table-wrap"><table class="table">
    <thead><tr><th>Dossier</th><th>Patient</th><th>CIN / Téléphone</th><th>Couverture</th><th>Docs</th><th></th></tr></thead>
    <tbody>${patients.map((p) => `<tr>
      <td class="num"><strong>${esc(p.num_dossier)}</strong></td>
      <td>${esc(p.prenom)} ${esc(p.nom)}<br><span class="small muted">${esc(p.date_naissance || "")}${p.ville ? ` • ${esc(p.ville)}` : ""}</span></td>
      <td class="num">${esc(p.cin || "—")}<br><span class="small muted">${esc(p.telephone || "")}</span></td>
      <td>${esc(p.couverture || "—")}${p.num_affiliation ? `<br><span class="small muted num">${esc(p.num_affiliation)}</span>` : ""}</td>
      <td class="num">${esc(p.nb_documents)}</td>
      <td><button class="btn small" data-patient="${p.id}" type="button">Historique</button></td></tr>`).join("")}
    </tbody></table></div>`;
}

function bindPatients() {
  const submitPatient = async (confirmerDoublon) => {
    const payload = {
      nom: $("#p-nom").value, prenom: $("#p-prenom").value,
      date_naissance: $("#p-naissance").value || null,
      telephone: $("#p-tel").value || null,
      cin: $("#p-cin").value || null, ville: $("#p-ville").value || null,
      couverture: $("#p-couverture").value || null,
      num_affiliation: $("#p-affiliation").value || null,
      confirmer_doublon: confirmerDoublon,
    };
    try {
      const data = await api("/api/patients", {
        method: "POST", body: JSON.stringify(payload),
      });
      toast(`Dossier ${data.patient.num_dossier} créé en base SQL`);
      renderApp("patients");
    } catch (err) {
      let detail = null;
      try { detail = JSON.parse(err.message); } catch { /* message simple */ }
      const box = $("#patient-error");
      if (detail && detail.code === "DOUBLON_POSSIBLE") {
        box.innerHTML = `<div class="error-box" role="alert">${esc(detail.message)}<br>
          <button class="btn small" id="confirm-duplicate" type="button" style="margin-top:10px">
            Ce n'est pas la même personne : créer quand même</button></div>`;
        $("#confirm-duplicate").addEventListener("click", () => submitPatient(true));
      } else if (detail && detail.patient) {
        box.innerHTML = `<div class="error-box" role="alert">${esc(detail.message)}<br>
          <button class="btn small" data-patient="${detail.patient.id}" type="button" style="margin-top:10px">
            Ouvrir le dossier existant</button></div>`;
        bindPatientButtons(box);
      } else {
        box.innerHTML = `<div class="error-box" role="alert">${esc(err.message)}</div>`;
      }
    }
  };
  $("#patient-form").addEventListener("submit", (e) => {
    e.preventDefault();
    submitPatient(false);
  });
  $("#patient-search").addEventListener("submit", async (e) => {
    e.preventDefault();
    const q = $("#patient-q").value;
    try {
      const data = await api(`/api/patients?q=${encodeURIComponent(q)}`);
      $("#patient-list").innerHTML = patientTableHtml(data.patients);
      bindPatientButtons($("#patient-list"));
    } catch (err) { toast(err.message); }
  });
  bindPatientButtons(document);
}

function bindPatientButtons(root) {
  $$("[data-patient]", root).forEach((btn) => btn.addEventListener("click", async () => {
    const box = $("#patient-detail");
    if (!box) return;
    box.innerHTML = `<div class="skeleton"></div>`;
    try {
      const data = await api(`/api/patients/${btn.dataset.patient}`);
      const p = data.patient;
      box.innerHTML = `<h3 style="font-size:17px;margin-bottom:8px">${esc(p.prenom)} ${esc(p.nom)} • ${esc(p.num_dossier)}</h3>
        <p class="small muted">CIN ${esc(p.cin || "—")} • ${esc(p.telephone || "—")} • ${esc(p.ville || "—")} •
        ${esc(p.couverture || "Couverture non renseignée")}${p.num_affiliation ? ` • Affiliation ${esc(p.num_affiliation)}` : ""}</p>
        <p><button class="btn small" id="export-patient" type="button">⬇ Exporter le dossier complet (ZIP)</button>
        <span class="tech">GET /api/patients/${p.id}/export — originaux + fiche JSON, journalisé</span></p>` +
        (data.documents.length ? data.documents.map(docRowHtml).join("")
          : `<div class="empty">Aucun document pour ce patient.</div>`);
      bindDocRows(box);
      $("#export-patient").addEventListener("click", async () => {
        try {
          const res = await fetch(`/api/patients/${p.id}/export`, { credentials: "same-origin" });
          if (!res.ok) throw new Error(`Export refusé (${res.status})`);
          const blob = await res.blob();
          const url = URL.createObjectURL(blob);
          const a = document.createElement("a");
          a.href = url;
          a.download = `dossier-${p.num_dossier}.zip`;
          a.click();
          URL.revokeObjectURL(url);
          toast("Dossier patient exporté (ZIP journalisé)");
        } catch (err) { toast(err.message); }
      });
    } catch (err) { box.innerHTML = `<div class="error-box">${esc(err.message)}</div>`; }
  }));
}

/* ============================== IMPORT ============================== */
async function viewUpload() {
  return `
  <div class="page-head"><div><h1>Importer des scans (OCR)</h1>
    <p class="muted" style="margin:6px 0 0">US-01 / US-02 • POST /api/documents/upload-batch • import en lot, photo mobile acceptée, doublons détectés par empreinte SHA-256.</p></div></div>
  <div class="grid-2">
    <section class="card">
      <form id="upload-form" class="form-grid">
        <div class="upload-drop" id="drop">
          <div style="font-size:38px" aria-hidden="true">⛶</div>
          <strong>Glissez un ou plusieurs scans ici, ou choisissez les fichiers</strong>
          <p class="small muted">PDF, JPG, JPEG, JFIF, PNG, WebP, BMP, TIFF, TXT — 25 Mo par fichier. Sur téléphone, la caméra peut être proposée pour photographier le document.</p>
          <input type="file" id="up-file" accept=".pdf,.jpg,.jpeg,.jfif,.png,.webp,.bmp,.tif,.tiff,.txt,image/*" multiple required aria-label="Fichiers à importer">
          <p class="small muted" id="up-count">Aucun fichier sélectionné</p>
        </div>
        <div><label class="flabel" for="up-patient">Patient du dossier</label>
          <select class="input" id="up-patient">
            <option value="">— Sans patient (à rattacher plus tard) —</option>
            ${state.patients.map((p) => `<option value="${p.id}">${esc(p.prenom)} ${esc(p.nom)} • ${esc(p.num_dossier)}${p.cin ? ` • CIN ${esc(p.cin)}` : ""}</option>`).join("")}
          </select></div>
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px">
          <div><label class="flabel" for="up-service">Service</label>
            <select class="input" id="up-service">${SERVICES.map((v) => `<option>${esc(v)}</option>`).join("")}</select></div>
          <div><label class="flabel" for="up-priorite">Priorité</label>
            <select class="input" id="up-priorite">${PRIORITES.map((v) => `<option>${esc(v)}</option>`).join("")}</select></div>
          <div><label class="flabel" for="up-source">Source</label>
            <select class="input" id="up-source">
              <option>Scan</option><option>Import fichier</option><option>Photo mobile</option>
            </select></div>
          <div><label class="flabel" for="up-type">Type de document</label>
            <select class="input" id="up-type">
              <option value="">Détection automatique IA</option>
              ${["Bilan biologique", "Ordonnance", "Compte rendu", "Compte rendu opératoire", "Certificat médical", "Imagerie", "Lettre de sortie", "Fiche d'urgence", "Dossier de suivi", "Questionnaire médical", "Lettre de liaison", "Facture médicale", "Autre"]
                .map((v) => `<option>${esc(v)}</option>`).join("")}
            </select></div>
          <div><label class="flabel" for="up-assigne">Assigner à</label>
            <select class="input" id="up-assigne">
              <option value="">— Non assigné —</option>
              ${state.assignables.map((u) => `<option value="${u.id}">${esc(u.nom_complet)} (${esc(u.role)})</option>`).join("")}
            </select></div>
          <div><label class="flabel" for="up-date">Date du document</label>
            <input class="input" id="up-date" placeholder="JJ/MM/AAAA (sinon détectée)"></div>
        </div>
        <div class="progress" id="up-progress" hidden><i style="width:0%"></i></div>
        <div id="up-error"></div>
        <button class="btn primary" type="submit" style="min-height:52px">Importer + Extraire OCR/NLP</button>
        <p class="tech">Même fichier réimporté pour le même patient : doublon signalé, aucun écrasement silencieux.</p>
      </form>
    </section>
    <section class="card" id="upload-result">
      <h2 style="font-size:19px;margin-bottom:10px">Résultat d'import et d'extraction</h2>
      <p class="muted">Chaque fichier donne un résultat clair : importé, doublon ou erreur. Les documents stockés apparaissent dans la file de travail, triés par priorité puis ancienneté.</p>
      <div class="ok-box">Pipeline : Import → OCR IA → NLP → Vue Scindée → Base SQL.<br>
      <span class="small">Images (JPG/JFIF/PNG/WebP/BMP/TIFF) et PDF scannés : OCR RapidOCR intégré au projet, français/arabe/anglais. Le manuscrit reste à vérifier champ par champ.</span></div>
    </section>
  </div>`;
}

function bindUpload() {
  const drop = $("#drop");
  const input = $("#up-file");
  const showCount = () => {
    $("#up-count").textContent = input.files.length
      ? `${input.files.length} fichier(s) : ${[...input.files].map((f) => f.name).join(", ")}`
      : "Aucun fichier sélectionné";
  };
  input.addEventListener("change", showCount);
  ["dragenter", "dragover"].forEach((ev) => drop.addEventListener(ev, (e) => {
    e.preventDefault(); drop.classList.add("drag");
  }));
  ["dragleave", "drop"].forEach((ev) => drop.addEventListener(ev, (e) => {
    e.preventDefault(); drop.classList.remove("drag");
  }));
  drop.addEventListener("drop", (e) => {
    if (e.dataTransfer.files.length) {
      input.files = e.dataTransfer.files;
      showCount();
    }
  });
  $("#upload-form").addEventListener("submit", (e) => {
    e.preventDefault();
    if (!input.files.length) return;
    const form = new FormData();
    [...input.files].forEach((file) => form.append("files", file));
    const champs = {
      patient_id: $("#up-patient").value, service: $("#up-service").value,
      priorite: $("#up-priorite").value, source: $("#up-source").value,
      type_document: $("#up-type").value, assigned_to: $("#up-assigne").value,
      date_document: $("#up-date").value,
    };
    Object.entries(champs).forEach(([cle, valeur]) => {
      if (valeur) form.append(cle, valeur);
    });
    const bar = $("#up-progress");
    bar.hidden = false;
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/documents/upload-batch");
    xhr.withCredentials = true;
    xhr.upload.addEventListener("progress", (ev) => {
      if (ev.lengthComputable) bar.firstElementChild.style.width = `${Math.round((ev.loaded / ev.total) * 100)}%`;
    });
    xhr.addEventListener("load", () => {
      let data = null;
      try { data = JSON.parse(xhr.responseText); } catch { /* ignore */ }
      if (xhr.status >= 200 && xhr.status < 300 && data && data.resultats) {
        $("#upload-result").innerHTML = `
          <h2 style="font-size:19px;margin-bottom:10px">Import terminé</h2>
          <p><span class="badge green">${esc(data.importes)} importé(s)</span>
             <span class="badge amber">${esc(data.doublons)} doublon(s)</span>
             <span class="badge red">${esc(data.erreurs)} erreur(s)</span></p>
          ${data.resultats.map((r) => r.statut === "importe"
            ? `<div class="doc-row"><span class="doc-icon" aria-hidden="true">✓</span>
                 <div><strong>${esc(r.document.code)} — ${esc(r.fichier)}</strong>
                 <div class="small muted">${esc(r.document.service)} • Priorité ${esc(r.document.priorite)} • Confiance ${esc(r.document.confiance_globale)}%</div></div>
                 <button class="btn navy small" data-open-doc="${r.document.id}" type="button">Vue Scindée ↗</button></div>`
            : `<div class="error-box" role="alert" style="margin-bottom:10px">
                 <strong>${esc(r.fichier)}</strong> — ${esc(r.message || "Import refusé")}</div>`).join("")}`;
        bindDocRows($("#upload-result"));
        toast(`Import en lot : ${data.importes} importé(s), ${data.doublons} doublon(s), ${data.erreurs} erreur(s)`);
      } else {
        const detail = data && data.detail;
        $("#up-error").innerHTML = `<div class="error-box" role="alert">${esc(
          (detail && detail.message) || detail || "Import refusé")}</div>`;
      }
    });
    xhr.addEventListener("error", () => {
      $("#up-error").innerHTML = `<div class="error-box" role="alert">Erreur réseau pendant l'import</div>`;
    });
    xhr.send(form);
  });
}

/* ============================== RECHERCHE ============================== */
async function viewSearch() {
  return `
  <div class="page-head"><div><h1>Recherche Plein Texte (&lt;1s)</h1>
    <p class="muted" style="margin:6px 0 0">US-05 / US-06 • GET /api/documents/search • mot-clé, patient, constante, date, langue FR/AR.</p></div></div>
  <section class="card">
    <form id="search-form" style="display:grid;grid-template-columns:minmax(0,1fr) auto auto auto;gap:10px" class="search-grid">
      <input class="input" id="s-q" type="search" placeholder="Ex : glycémie, Bennani, DOS-8821, CIN, téléphone, بناني…" value="${esc(state.pendingSearch || "")}" aria-label="Mot-clé">
      <select class="input" id="s-statut" aria-label="Statut" style="width:auto">
        <option value="">Tous statuts</option><option value="EXTRAIT_IA">EXTRAIT_IA</option>
        <option value="VALIDE">VALIDÉ SQL</option></select>
      <select class="input" id="s-langue" aria-label="Langue" style="width:auto">
        <option value="">FR + عربي</option><option value="FR">FR</option>
        <option value="AR">AR</option><option value="FR_AR">FR_AR</option></select>
      <button class="btn primary" type="submit">Rechercher</button>
      <select class="input" id="s-service" aria-label="Service" style="width:auto">
        <option value="">Tous services</option>
        ${SERVICES.map((v) => `<option>${esc(v)}</option>`).join("")}</select>
      <select class="input" id="s-priorite" aria-label="Priorité" style="width:auto">
        <option value="">Toutes priorités</option>
        ${PRIORITES.map((v) => `<option>${esc(v)}</option>`).join("")}</select>
      <select class="input" id="s-assigne" aria-label="Assigné à" style="width:auto">
        <option value="">Tous les assignés</option>
        ${state.assignables.map((u) => `<option value="${u.id}">${esc(u.nom_complet)}</option>`).join("")}</select>
    </form>
    <div id="search-results" style="margin-top:18px"></div>
  </section>`;
}

async function runSearch() {
  const box = $("#search-results");
  box.innerHTML = `<div class="skeleton"></div>`;
  const params = new URLSearchParams({
    q: $("#s-q").value, statut: $("#s-statut").value, langue: $("#s-langue").value,
    service: $("#s-service").value, priorite: $("#s-priorite").value,
  });
  if ($("#s-assigne").value) params.set("assigned_to", $("#s-assigne").value);
  try {
    const data = await api(`/api/documents/search?${params}`);
    box.innerHTML = `<p class="small muted">${esc(data.total)} résultat(s) dans le stockage SQL</p>` +
      (data.documents.length ? data.documents.map(docRowHtml).join("")
        : `<div class="empty">Aucun document ne correspond. Essayez un autre mot-clé (FR ou عربي).</div>`);
    bindDocRows(box);
  } catch (err) {
    box.innerHTML = `<div class="error-box" role="alert">${esc(err.message)}</div>`;
  }
}

function bindSearch() {
  $("#search-form").addEventListener("submit", (e) => { e.preventDefault(); runSearch(); });
  $("#s-q").addEventListener("input", () => {
    clearTimeout(state.searchTimer);
    state.searchTimer = setTimeout(runSearch, 350);
  });
  runSearch();
}

/* ============================== JOURNAL + ADMIN ============================== */
async function viewJournal() {
  if (state.user.role === "admin") {
    const [data, acces] = await Promise.all([
      api("/api/admin/logs"), api("/api/admin/audit-logs"),
    ]);
    return `
    <div class="page-head"><div><h1>Journal Correction_Logs</h1>
      <p class="muted" style="margin:6px 0 0">Audit médico-légal global • GET /api/admin/logs • rôle admin (RBAC).</p></div></div>
    <section class="card" style="margin-bottom:16px"><h2 style="font-size:19px;margin-bottom:10px">Journal d'accès (Audit_Logs)</h2>
      <p class="tech">GET /api/admin/audit-logs — connexions, consultations, téléchargements, exports, validations, actions admin.</p>
      ${acces.logs.length ? `<div class="table-wrap"><table class="table">
        <thead><tr><th>Quand</th><th>Qui</th><th>Action</th><th>Détail</th><th>IP</th></tr></thead>
        <tbody>${acces.logs.slice(0, 50).map((log) => `<tr>
          <td class="num">${esc((log.created_at || "").replace("T", " ").slice(0, 19))}</td>
          <td>${esc(log.utilisateur || "—")}</td><td><span class="badge navy">${esc(log.action)}</span></td>
          <td>${esc(log.detail)}</td><td class="num">${esc(log.adresse_ip || "—")}</td></tr>`).join("")}
        </tbody></table></div>` : `<div class="empty">Aucun accès journalisé.</div>`}
    </section>
    <section class="journal" style="margin:0"><h3>Journal d'audit médico-légal automatique (Correction_Logs)</h3>
      ${data.logs.length ? data.logs.map((log) => `
        <div class="entry"><strong>LOG#${esc(log.id)}</strong> • ${esc(log.document_code || "")} • ${esc(log.auteur || "")} • ${esc((log.created_at || "").replace("T", " ").slice(0, 19))}<br>
        champ : ${esc(log.nom_champ)} — <s>${esc(log.ancienne_valeur)}</s> → <strong>${esc(log.nouvelle_valeur)}</strong>
        <span class="tech" style="color:#9AD3B8">ancienne_valeur → nouvelle_valeur • ${esc(log.action)}</span></div>`).join("")
        : `<p>Aucune correction journalisée pour l'instant.</p>`}
    </section>`;
  }
  const docs = state.documents;
  return `
  <div class="page-head"><div><h1>Journal Correction_Logs</h1>
    <p class="muted" style="margin:6px 0 0">Le journal global est réservé au rôle admin (RBAC). Le journal de chaque document est visible dans sa Vue Scindée.</p></div></div>
  <section class="card">${docs.length ? docs.map(docRowHtml).join("")
    : `<div class="empty">Aucun document stocké.</div>`}</section>`;
}

async function viewAdmin() {
  if (state.user.role !== "admin") {
    return `<div class="error-box" role="alert">Accès refusé : Paramètres RBAC et Audit Médico-Légal sont réservés au rôle admin.</div>`;
  }
  const [users, logs, acces] = await Promise.all([
    api("/api/admin/users"), api("/api/admin/logs"), api("/api/admin/audit-logs"),
  ]);
  const s = state.stats;
  return `
  <div class="page-head"><div><h1>Paramètres RBAC &amp; Audit Médico-Légal</h1>
    <p class="muted" style="margin:6px 0 0">Table Users • GET/PATCH /api/admin/users • GET /api/admin/logs • admin seulement.</p></div></div>
  <section class="card" style="margin-bottom:16px"><h2 style="font-size:19px;margin-bottom:12px">Utilisateurs (${esc(users.users.length)})</h2>
    <div class="table-wrap"><table class="table">
      <thead><tr><th>Nom</th><th>Email</th><th>Rôle</th><th>Actif</th><th></th></tr></thead>
      <tbody>${users.users.map((u) => `<tr>
        <td><strong>${esc(u.nom_complet)}</strong></td><td>${esc(u.email)}</td>
        <td><select class="input" data-user-role="${u.id}" style="width:auto;min-height:40px" aria-label="Rôle de ${esc(u.email)}">
          ${["secretaire", "medecin", "admin"].map((r) =>
            `<option value="${r}" ${u.role === r ? "selected" : ""}>${r}</option>`).join("")}</select></td>
        <td>${u.actif ? '<span class="badge green">Actif</span>' : '<span class="badge red">Désactivé</span>'}</td>
        <td style="white-space:nowrap"><button class="btn small" data-user-reset="${u.id}" type="button">Réinitialiser mot de passe</button>
          <button class="btn small" data-user-toggle="${u.id}" data-actif="${u.actif ? "0" : "1"}" type="button">
          ${u.actif ? "Désactiver" : "Réactiver"}</button></td></tr>`).join("")}
      </tbody></table></div></section>
  <section class="card" style="margin-bottom:16px"><h2 style="font-size:19px;margin-bottom:10px">Statistiques de la clinique</h2>
    <p class="small muted" style="margin:0">
      Par statut : ${Object.entries(s.par_statut).map(([k, v]) => `${esc(k)} ${esc(v)}`).join(" • ")}<br>
      En attente par service : ${Object.entries(s.par_service).map(([k, v]) => `${esc(k)} ${esc(v)}`).join(" • ") || "—"}<br>
      7 jours : ${esc(s.periodes["7_jours"].importes)} importé(s) / ${esc(s.periodes["7_jours"].valides)} validé(s) •
      30 jours : ${esc(s.periodes["30_jours"].importes)} importé(s) / ${esc(s.periodes["30_jours"].valides)} validé(s)<br>
      Temps moyen import → validation : ${s.temps_moyen_validation_heures === null ? "—" : `${esc(s.temps_moyen_validation_heures)} h`} •
      Taux de rectification : ${esc(s.taux_rectification)}% • Utilisateurs actifs : ${esc(s.utilisateurs_actifs)} •
      Alertes critiques en attente : ${esc(s.nb_alertes_critiques)}
    </p>
    <p class="tech">Sauvegarde : python -m scripts.backup (base + originaux, archive vérifiée). Voir docs/DEPLOIEMENT-CLINIQUE.md.</p>
  </section>
  <section class="card" style="margin-bottom:16px"><h2 style="font-size:19px;margin-bottom:10px">Journal d'accès récent (Audit_Logs)</h2>
    ${acces.logs.length ? acces.logs.slice(0, 20).map((log) => `
      <p class="small" style="margin:6px 0"><span class="num">${esc((log.created_at || "").replace("T", " ").slice(0, 19))}</span>
      • <strong>${esc(log.utilisateur || "—")}</strong> • <span class="badge navy">${esc(log.action)}</span>
      ${esc(log.detail)}</p>`).join("") : `<p class="muted">Aucun accès journalisé.</p>`}
  </section>
  <section class="journal" style="margin:0"><h3>Journal d'audit médico-légal (Correction_Logs) — ${esc(logs.logs.length)} entrées</h3>
    ${logs.logs.length ? logs.logs.map((log) => `
      <div class="entry"><strong>LOG#${esc(log.id)}</strong> • ${esc(log.document_code || "")} • ${esc(log.auteur || "")}<br>
      ${esc(log.nom_champ)} : <s>${esc(log.ancienne_valeur)}</s> → <strong>${esc(log.nouvelle_valeur)}</strong></div>`).join("")
      : `<p>Aucune entrée d'audit.</p>`}
  </section>`;
}

function bindAdmin() {
  $$("[data-user-role]").forEach((sel) => sel.addEventListener("change", async () => {
    try {
      await api(`/api/admin/users/${sel.dataset.userRole}`, {
        method: "PATCH", body: JSON.stringify({ role: sel.value }),
      });
      toast("Rôle mis à jour (RBAC)");
    } catch (err) { toast(err.message); renderApp("admin"); }
  }));
  $$("[data-user-reset]").forEach((btn) => btn.addEventListener("click", async () => {
    const nouveau = prompt("Nouveau mot de passe temporaire (10 caractères, majuscule, minuscule, chiffre, spécial). L'utilisateur devra le changer :");
    if (nouveau === null) return;
    try {
      await api(`/api/admin/users/${btn.dataset.userReset}/reset-password`, {
        method: "POST", body: JSON.stringify({ nouveau_mot_de_passe: nouveau }),
      });
      toast("Mot de passe réinitialisé ; anciennes sessions révoquées");
    } catch (err) { toast(err.message); }
  }));
  $$("[data-user-toggle]").forEach((btn) => btn.addEventListener("click", async () => {
    try {
      await api(`/api/admin/users/${btn.dataset.userToggle}`, {
        method: "PATCH", body: JSON.stringify({ actif: btn.dataset.actif === "1" }),
      });
      renderApp("admin");
    } catch (err) { toast(err.message); }
  }));
}

/* ============================== VUE SCINDÉE / PARAPHE (3A/3B) ============================== */
const nomPatient = (doc) => doc.patient
  ? `${doc.patient.prenom || ""} ${doc.patient.nom || ""}`.trim()
  : (doc.categorie || "Sans patient");

function filtrerDocs(q) {
  const norm = (s) => String(s ?? "").toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "");
  const nq = norm(q).trim();
  if (!nq) return state.documents;
  const numerique = /^\d+$/.test(nq);
  return state.documents.filter((doc) => {
    const nom = norm(nomPatient(doc));
    const code = norm(doc.code);
    const dossier = norm(doc.patient && doc.patient.num_dossier);
    return nom.includes(nq) || code.includes(nq) || dossier.includes(nq)
      || (numerique && String(doc.id) === nq);
  });
}

function patientItemHtml(doc, activeId) {
  const valide = doc.statut === "VALIDE";
  return `
    <button type="button" class="patient-item ${doc.id === activeId ? "active" : ""}"
      data-queue="${doc.id}" aria-pressed="${doc.id === activeId}">
      <span class="p-name">${esc(nomPatient(doc))}</span>
      <span class="p-meta">${esc(doc.code)}${doc.patient && doc.patient.num_dossier ? ` • ${esc(doc.patient.num_dossier)}` : ""}</span>
      <span class="p-stat ${valide ? "ok" : ""}">${valide ? "✓ Validé" : `${esc(doc.nb_paraphes)}/${esc(doc.nb_champs)} paraphes`}</span>
    </button>`;
}

async function viewVerify() {
  const waiting = state.documents.filter((d) => d.statut !== "VALIDE");
  const targetId = state.pendingDocId
    || (waiting[0] && waiting[0].id)
    || (state.documents[0] && state.documents[0].id);
  state.pendingDocId = null;
  if (!targetId) {
    return `<div class="empty">Aucun document stocké. Importez un scan pour commencer la validation humaine.</div>`;
  }
  const data = await api(`/api/documents/${targetId}`);
  const d = data.document;
  state.currentDoc = d;
  state.paraphes = new Set(d.champs.filter((f) => f.paraphe_at).map((f) => f.id));
  state.activeField = d.champs.length ? d.champs[0].id : null;
  state.zoom = 100;

  const docsFiltres = filtrerDocs(state.docSearch);
  const patientItems = docsFiltres.length
    ? docsFiltres.map((doc) => patientItemHtml(doc, d.id)).join("")
    : `<p class="small muted" style="padding:8px 4px;margin:0">Aucun patient trouvé pour « ${esc(state.docSearch)} ».</p>`;
  const selectOptions = state.documents.map((doc) => `
    <option value="${doc.id}" ${doc.id === d.id ? "selected" : ""}>${esc(nomPatient(doc))} — ${esc(doc.code)}${doc.statut === "VALIDE" ? " ✓" : ""}</option>`).join("");

  const isImage = d.mime_type.startsWith("image/");
  const viewerInner = isImage
    ? `<img src="/api/documents/${d.id}/file?preview=1" alt="Scan original ${esc(d.fichier_nom_original)}">`
    : `<iframe src="/api/documents/${d.id}/file" title="Scan original ${esc(d.fichier_nom_original)}"></iframe>`;
  const zones = d.champs.filter((f) => f.zone).map((f, i) => `
    <button type="button" class="zone ${f.score_confiance < 80 ? "low" : ""} ${f.id === state.activeField ? "active" : ""}"
      data-zone="${f.id}" style="left:${f.zone.x}%;top:${f.zone.y}%;width:${f.zone.w}%;height:${Math.max(f.zone.h, 2.5)}%"
      aria-label="Zone OCR réelle : ${esc(f.libelle)}, confiance ${esc(f.score_confiance)} pour cent">
      <span class="ztag">${esc(f.libelle.toUpperCase())} · ${esc(f.score_confiance)}%</span>
    </button>`).join("");

  const fieldsHtml = d.champs.map((f) => fieldCardHtml(d, f)).join("");
  const journalHtml = d.journal.length ? d.journal.map((log) => `
    <div class="entry"><strong>LOG#${esc(log.id)}</strong> • ${esc(log.auteur || "")} • ${esc((log.created_at || "").replace("T", " ").slice(0, 19))}<br>
      champ : ${esc(log.nom_champ)} — <s>${esc(log.ancienne_valeur)}</s> → <strong>${esc(log.nouvelle_valeur)}</strong><br>
      <span class="tech" style="color:#9AD3B8">ancienne_valeur → nouvelle_valeur • Export JSON (SIH / HL7 FHIR)</span></div>`).join("")
    : `<p class="small" style="margin:0">Aucune correction journalisée pour ce document.</p>`;

  return `
  <div class="verify-grid">
    <aside class="patient-rail" aria-label="Patients et documents scannés">
      <div class="rail-head">
        <h2>Patients</h2>
        <span class="badge navy">${state.documents.length}</span>
      </div>
      <label class="rail-label" for="patient-search">Recherche par nom, prénom ou ID document</label>
      <input id="patient-search" class="input" type="search" autocomplete="off"
        placeholder="Ex. Bennani, Amine, DOC-2050…" value="${esc(state.docSearch)}"
        aria-label="Rechercher un patient par nom, prénom ou identifiant de document">
      <label class="rail-label" for="patient-select">Liste déroulante des documents</label>
      <select id="patient-select" class="input" aria-label="Choisir un patient dans la liste">${selectOptions}</select>
      <div class="patient-list" id="patient-list" role="list">${patientItems}</div>
    </aside>
    <div class="verify-main">
      <div class="mobile-tabs" role="group" aria-label="Affichage mobile">
        <button type="button" data-mtab="scan" aria-pressed="${state.mobileTab === "scan"}">Scan Original</button>
        <button type="button" data-mtab="data" aria-pressed="${state.mobileTab === "data"}">Données IA &amp; Audit</button>
      </div>
      <div class="split">
        <section class="viewer" id="viewer-pane" aria-label="Document original">
          <div class="viewer-bar">
            <span aria-hidden="true">🗎</span><span class="fname">${esc(d.fichier_nom_original)} (Page 1/1)</span>
            <button type="button" id="zoom-out" aria-label="Réduire le zoom">−</button>
            <span class="num" id="zoom-label">100%</span>
            <button type="button" id="zoom-in" aria-label="Augmenter le zoom">+</button>
            <button type="button" id="fullscreen" aria-label="Plein écran">⛶</button>
          </div>
          <div class="scan-wrap" id="scan-wrap">
            <div class="scan-inner" id="scan-inner">${viewerInner}${zones}</div>
          </div>
          <div class="viewer-foot">
            <span>● ${esc(d.champs.filter((f) => f.zone).length)} zone(s) OCR affichée(s)</span>
            <span>OCR &lt;80% : contrôle renforcé</span>
          </div>
        </section>
        <section id="data-pane" aria-label="Fiche clinique pré-remplie par l'IA">
          <div class="card">
            ${d.alertes_critiques && d.alertes_critiques.length ? `<div class="error-box" role="alert" style="margin-bottom:14px">
              ⚠ ${d.alertes_critiques.map((a) => `${esc(a.libelle)} : ${esc(a.valeur)}`).join(" • ")}
              — valeur(s) hors plage critique définie, à revérifier sur l'original. Pas un diagnostic.</div>` : ""}
            <div style="display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap">
              <div><h2 style="font-size:22px">Fiche Clinique Pré-remplie par l'IA</h2>
                <p class="small muted" style="margin:4px 0 0">Vérifiez la valeur brute de l'IA, corrigez-la si nécessaire, puis paraphez chaque champ.</p></div>
              <button class="btn small" id="open-pad" type="button">Mon paraphe ${sigSvg("", state.signature).replace('width="92" height="46"', 'width="46" height="23"')}</button>
            </div>
            <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:10px">${statutBadge(d)} ${prioriteBadge(d)} ${alerteBadge(d)}</div>
            <div style="display:flex;justify-content:space-between;gap:10px;margin-top:16px">
              <strong style="color:var(--emerald)">Confiance globale ${esc(d.confiance_globale)}%</strong>
              <span class="small muted">Paraphes <strong class="num" id="paraphe-count">${esc(state.paraphes.size)}/${esc(d.champs.length)}</strong> champs</span>
            </div>
            <div class="progress" style="margin:8px 0 4px"><i id="paraphe-bar" style="width:${d.champs.length ? (state.paraphes.size / d.champs.length) * 100 : 0}%"></i></div>
            <p class="small muted">${esc(d.resume)}</p>
            <div id="fields">${fieldsHtml}</div>
            <label class="confirm-row">
              <input type="checkbox" id="confirm-check" ${d.statut === "VALIDE" ? "checked disabled" : ""}>
              <span>Je confirme avoir vérifié le scan et corrigé les données cliniques. Validation humaine obligatoire.</span>
            </label>
            <div class="action-row">
              <button class="btn" id="export-json" type="button">Export JSON SIH</button>
              <button class="btn" id="pdf-fiche" type="button" ${d.statut === "VALIDE" ? "" : "disabled title=\"Disponible après la validation du document\""}>📄 Fiche PDF validée</button>
              <button class="btn primary" id="validate-main" type="button" style="min-height:54px" ${d.statut === "VALIDE" ? "disabled" : ""}>
                ${d.statut === "VALIDE" ? "✓ VALIDÉ SQL" : `${esc(t("confirm"))} ✓`}</button>
            </div>
            ${d.statut !== "VALIDE" ? `<button class="btn small" id="delete-doc" type="button" style="margin-top:12px;color:var(--red)">Supprimer ce brouillon</button>` : ""}
          </div>
          <section class="journal journal-sep" aria-label="Journal des logs d'audit">
            <h3>Journal des LOGS — audit médico-légal (Correction_Logs)</h3>
            <div id="journal-entries">${journalHtml}</div>
          </section>
        </section>
      </div>
    </div>
  </div>
  <dialog id="pad-dialog" aria-labelledby="pad-title">
    <h2 id="pad-title" style="font-size:22px">Mon paraphe</h2>
    <p class="muted">Tracez vos initiales au doigt, au stylet ou à la souris. Elles signeront chaque champ que vous paraphez.</p>
    <svg id="pad-svg" viewBox="0 0 200 100" role="img" aria-label="Zone de tracé du paraphe"></svg>
    <div class="dialog-actions">
      <button class="btn small" id="pad-clear" type="button">Effacer</button>
      <button class="btn small" id="pad-model" type="button">Reprendre le modèle</button>
      <button class="btn small" id="pad-cancel" type="button">Annuler</button>
      <button class="btn primary small" id="pad-save" type="button">Enregistrer</button>
    </div>
  </dialog>`;
}

function fieldCardHtml(d, f) {
  const signed = state.paraphes.has(f.id);
  const low = f.score_confiance < 80;
  const val = String(f.valeur_validee ?? "");
  const ia = String(f.valeur_ia ?? "");
  const changed = val.trim() !== ia.trim();
  const locked = d.statut === "VALIDE";
  const rtl = /[\u0600-\u06FF]/.test(val || ia);
  const flagLabel = changed ? (signed || locked ? "Faux par IA" : "Valeur IA barrée") : "";
  return `
  <article class="field-card ${low && !signed ? "low" : ""} ${signed ? "signed" : ""} ${changed ? "corrected" : ""} ${f.id === state.activeField ? "active" : ""}"
      data-field-card="${f.id}" ${rtl ? 'dir="rtl"' : ""}>
    <div class="field-head">
      <h3>${esc(f.libelle)}</h3>
      <span class="badge ${low ? "amber" : "green"}">${f.score_confiance <= 0 ? "⚠ Non lu par l'OCR — à compléter" : low ? "⚠ Confiance faible — à vérifier" : "Lu par l'OCR — à vérifier"}${f.score_confiance > 0 ? ` ${esc(f.score_confiance)}%` : ""}</span>
      <span class="badge ${signed || locked ? "red" : "amber"}" data-ia-flag="${f.id}" ${changed ? "" : "hidden"}>${flagLabel}</span>
      <span style="flex:1"></span>
      <span class="tech">${esc(f.nom_champ)}</span>
    </div>
    <div class="diff ${changed ? "changed" : ""}" data-diff="${f.id}">
      <div class="box ia"><div class="lbl">Valeur brute IA${f.score_confiance > 0 ? ` • OCR ${esc(f.score_confiance)}%` : " • non lu"}</div>
        <div class="ia-val ${changed ? "struck" : ""}" data-ia-val="${f.id}" ${rtl ? 'dir="rtl"' : ""}>${esc(f.valeur_ia)}</div></div>
      <span class="arrow" aria-hidden="true">→</span>
      ${signed || locked
        ? `<div class="box val signed-val"><div class="lbl">Valeur validée ${changed ? "• faux par IA corrigé" : "• conforme IA"}</div>
             <div class="val-ok" data-val-ok="${f.id}" ${rtl ? 'dir="rtl"' : ""}>${esc(val)}</div></div>`
        : `<div class="box val"><div class="lbl">Valeur à valider • modifiable</div>
             <input data-field-input="${f.id}" value="${esc(val)}" ${rtl ? 'dir="rtl"' : ""}
               aria-label="Valeur à valider : ${esc(f.libelle)}"></div>`}
    </div>
    ${gaugeHtml(f)}
    <div class="field-foot">
      ${signed || locked
        ? `<span data-sig-slot="${f.id}">${sigSvg()}</span>
           <span class="valide-chip" title="Valeur relue, corrigée si besoin et paraphée">✓ Valeur validée</span>
           <span class="small" style="color:var(--emerald);font-weight:700">Paraphé par ${esc(state.user.nom_complet)}</span>
           ${!locked ? `<button class="btn small" data-unparaphe="${f.id}" type="button">Retirer le paraphe</button>` : ""}`
        : `<button class="btn ${low ? "navy" : "primary"} small" data-paraphe="${f.id}" type="button">✒ Parapher ce champ</button>
           <span class="small muted">Entrée dans le champ = parapher et avancer</span>`}
    </div>
  </article>`;
}

function refreshParapheProgress() {
  const d = state.currentDoc;
  const count = $("#paraphe-count");
  const bar = $("#paraphe-bar");
  if (count) count.textContent = `${state.paraphes.size}/${d.champs.length}`;
  if (bar) bar.style.width = `${d.champs.length ? (state.paraphes.size / d.champs.length) * 100 : 0}%`;
}

function setActiveField(fieldId, scroll = false) {
  state.activeField = fieldId;
  $$("[data-field-card]").forEach((card) =>
    card.classList.toggle("active", Number(card.dataset.fieldCard) === fieldId));
  $$("[data-zone]").forEach((zone) =>
    zone.classList.toggle("active", Number(zone.dataset.zone) === fieldId));
  if (scroll) {
    const card = $(`[data-field-card="${fieldId}"]`);
    if (card) card.scrollIntoView({ behavior: "smooth", block: "center" });
  }
}

function bindVerify() {
  const d = state.currentDoc;
  if (!d) return;

  /* Barre verticale des patients : recherche lettre par lettre + liste déroulante. */
  const searchInput = $("#patient-search");
  const patientList = $("#patient-list");
  if (searchInput) searchInput.addEventListener("input", () => {
    state.docSearch = searchInput.value;
    if (!patientList) return;
    const docs = filtrerDocs(state.docSearch);
    patientList.innerHTML = docs.length
      ? docs.map((doc) => patientItemHtml(doc, d.id)).join("")
      : `<p class="small muted" style="padding:8px 4px;margin:0">Aucun patient trouvé pour « ${esc(state.docSearch)} ».</p>`;
  });
  if (patientList) patientList.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-queue]");
    if (!btn) return;
    const id = Number(btn.dataset.queue);
    if (id === d.id) return;
    state.pendingDocId = id;
    state.docSearch = "";
    renderApp("verify");
  });
  const patientSelect = $("#patient-select");
  if (patientSelect) patientSelect.addEventListener("change", () => {
    const id = Number(patientSelect.value);
    if (id === d.id) return;
    state.pendingDocId = id;
    state.docSearch = "";
    renderApp("verify");
  });

  const applyMobileTab = () => {
    if (window.innerWidth > 820) return;
    $("#viewer-pane").style.display = state.mobileTab === "scan" ? "" : "none";
    $("#data-pane").style.display = state.mobileTab === "data" ? "" : "none";
    $$("[data-mtab]").forEach((b) =>
      b.setAttribute("aria-pressed", String(b.dataset.mtab === state.mobileTab)));
  };
  $$("[data-mtab]").forEach((btn) => btn.addEventListener("click", () => {
    state.mobileTab = btn.dataset.mtab;
    applyMobileTab();
  }));
  applyMobileTab();

  const setZoom = (z) => {
    state.zoom = Math.min(200, Math.max(60, z));
    $("#scan-inner").style.transform = `scale(${state.zoom / 100})`;
    $("#zoom-label").textContent = `${state.zoom}%`;
  };
  $("#zoom-in").addEventListener("click", () => setZoom(state.zoom + 25));
  $("#zoom-out").addEventListener("click", () => setZoom(state.zoom - 25));
  $("#fullscreen").addEventListener("click", () => {
    const wrap = $("#scan-wrap");
    if (wrap.requestFullscreen) wrap.requestFullscreen().catch(() => toast("Plein écran indisponible"));
  });

  $$("[data-zone]").forEach((zone) => zone.addEventListener("click", () => {
    if (window.innerWidth <= 820) { state.mobileTab = "data"; applyMobileTab(); }
    setActiveField(Number(zone.dataset.zone), true);
  }));

  const parapheField = (fieldId) => {
    const input = $(`[data-field-input="${fieldId}"]`);
    if (input && !input.value.trim()) { input.focus(); toast("Valeur vide : complétez le champ avant de parapher"); return; }
    state.paraphes.add(fieldId);
    const field = d.champs.find((f) => f.id === fieldId);
    if (field && input) field.valeur_validee = input.value;
    const card = $(`[data-field-card="${fieldId}"]`);
    if (card && field) {
      const fresh = document.createElement("div");
      fresh.innerHTML = fieldCardHtml(d, field);
      const newCard = fresh.firstElementChild;
      card.replaceWith(newCard);
      const slot = $(`[data-sig-slot="${fieldId}"]`);
      if (slot) slot.innerHTML = sigSvg("new");
      bindFieldEvents();
    }
    refreshParapheProgress();
    const next = d.champs.find((f) => !state.paraphes.has(f.id));
    if (next) setActiveField(next.id, true);
    else toast("Tous les champs sont paraphés : cochez la confirmation puis validez");
  };

  function bindFieldEvents() {
    $$("[data-paraphe]").forEach((btn) => {
      btn.onclick = () => parapheField(Number(btn.dataset.paraphe));
    });
    $$("[data-unparaphe]").forEach((btn) => {
      btn.onclick = () => {
        const fieldId = Number(btn.dataset.unparaphe);
        state.paraphes.delete(fieldId);
        const field = d.champs.find((f) => f.id === fieldId);
        const card = $(`[data-field-card="${fieldId}"]`);
        if (card && field) {
          const fresh = document.createElement("div");
          fresh.innerHTML = fieldCardHtml(d, field);
          card.replaceWith(fresh.firstElementChild);
          bindFieldEvents();
        }
        refreshParapheProgress();
        toast("Paraphe retiré", "Annuler", () => parapheField(fieldId));
      };
    });
    $$("[data-field-input]").forEach((input) => {
      input.onfocus = () => setActiveField(Number(input.dataset.fieldInput));
      input.onkeydown = (e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          parapheField(Number(input.dataset.fieldInput));
        }
      };
      input.oninput = () => {
        const field = d.champs.find((f) => f.id === Number(input.dataset.fieldInput));
        if (!field) return;
        field.valeur_validee = input.value;
        const changed = input.value.trim() !== String(field.valeur_ia ?? "").trim();
        const diff = $(`[data-diff="${field.id}"]`);
        if (diff) diff.classList.toggle("changed", changed);
        const iaEl = $(`[data-ia-val="${field.id}"]`);
        if (iaEl) iaEl.classList.toggle("struck", changed);
        const flag = $(`[data-ia-flag="${field.id}"]`);
        if (flag) {
          flag.hidden = !changed;
          flag.textContent = changed ? "Valeur IA barrée" : "";
          flag.className = "badge amber";
        }
        const card = $(`[data-field-card="${field.id}"]`);
        if (card) card.classList.toggle("corrected", changed);
      };
    });
    $$("[data-field-card]").forEach((card) => {
      card.onclick = (e) => {
        if (!e.target.closest("button,input")) setActiveField(Number(card.dataset.fieldCard));
      };
    });
  }
  bindFieldEvents();

  const doValidate = async () => {
    if (d.statut === "VALIDE") return;
    if (state.paraphes.size < d.champs.length) {
      toast(`Paraphe obligatoire : ${state.paraphes.size}/${d.champs.length} champs paraphés`);
      const next = d.champs.find((f) => !state.paraphes.has(f.id));
      if (next) setActiveField(next.id, true);
      return;
    }
    if (!$("#confirm-check").checked) {
      toast("Cochez la confirmation de vérification humaine");
      $("#confirm-check").focus();
      return;
    }
    try {
      const data = await api(`/api/documents/${d.id}/validate`, {
        method: "PUT",
        body: JSON.stringify({
          confirmation: true,
          champs: d.champs.map((f) => ({
            id: f.id,
            valeur_validee: ($(`[data-field-input="${f.id}"]`) || {}).value ?? f.valeur_validee,
            paraphe: state.paraphes.has(f.id),
          })),
        }),
      });
      toast(`${data.document.code} VALIDÉ SQL — journal Correction_Logs mis à jour`);
      state.pendingDocId = d.id;
      renderApp("verify");
    } catch (err) { toast(err.message); }
  };
  $("#validate-main").addEventListener("click", doValidate);

  $("#export-json").addEventListener("click", async () => {
    try {
      const res = await fetch(`/api/documents/${d.id}/export`, { credentials: "same-origin" });
      if (!res.ok) throw new Error(`Export refusé (${res.status})`);
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${d.code}-export-sih.json`;
      a.click();
      URL.revokeObjectURL(url);
      toast("Export JSON SIH téléchargé");
    } catch (err) { toast(err.message); }
  });

  const pdfBtn = $("#pdf-fiche");
  if (pdfBtn) pdfBtn.addEventListener("click", async () => {
    if (d.statut !== "VALIDE") return;
    pdfBtn.disabled = true;
    try {
      const res = await fetch(`/api/documents/${d.id}/pdf`, {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ paraphe: state.signature || [] }),
      });
      if (!res.ok) {
        let detail = `PDF refusé (${res.status})`;
        try { const j = await res.json(); if (j && j.detail) detail = j.detail; } catch { /* ignore */ }
        throw new Error(detail);
      }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${d.code}-fiche-clinique.pdf`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 2000);
      toast(`Fiche PDF ${d.code} téléchargée (champs validés uniquement)`);
    } catch (err) { toast(err.message); }
    finally { pdfBtn.disabled = false; }
  });
  const deleteBtn = $("#delete-doc");
  if (deleteBtn) deleteBtn.addEventListener("click", async () => {
    if (!confirm(`Supprimer le brouillon ${d.code} ? Un document validé ne peut jamais être supprimé.`)) return;
    try {
      await api(`/api/documents/${d.id}`, { method: "DELETE" });
      toast(`Brouillon ${d.code} supprimé du stockage`);
      renderApp("dashboard");
    } catch (err) { toast(err.message); }
  });

  /* Dialogue Mon paraphe */
  const dialog = $("#pad-dialog");
  const pad = $("#pad-svg");
  let draft = [...state.signature];
  let points = null;
  const pathOf = (pts) => "M" + pts.map((p) => p.join(" ")).join("L") + (pts.length < 2 ? "l.1 0" : "");
  const drawPad = () => {
    const strokes = points ? [...draft, pathOf(points)] : draft;
    pad.innerHTML = strokes.map((path) =>
      `<path d="${esc(path)}" fill="none" stroke="#0F2D4A" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"/>`).join("");
    $("#pad-save").disabled = !draft.length;
  };
  const at = (e) => {
    const r = pad.getBoundingClientRect();
    return [((e.clientX - r.left) / r.width) * 200, ((e.clientY - r.top) / r.height) * 100]
      .map((n) => Math.round(n * 10) / 10);
  };
  $("#open-pad").addEventListener("click", () => {
    draft = [...state.signature];
    drawPad();
    dialog.showModal();
  });
  pad.addEventListener("pointerdown", (e) => {
    if (draft.join() === state.signature.join() || draft.join() === MODEL_SIG.join()) draft = [];
    points = [at(e)];
    try { pad.setPointerCapture(e.pointerId); } catch { /* ignore */ }
    drawPad();
  });
  pad.addEventListener("pointermove", (e) => { if (points) { points.push(at(e)); drawPad(); } });
  ["pointerup", "pointercancel"].forEach((ev) => pad.addEventListener(ev, () => {
    if (points) { draft.push(pathOf(points)); points = null; drawPad(); }
  }));
  $("#pad-clear").addEventListener("click", () => { draft = []; drawPad(); });
  $("#pad-model").addEventListener("click", () => { draft = [...MODEL_SIG]; drawPad(); });
  $("#pad-cancel").addEventListener("click", () => dialog.close());
  $("#pad-save").addEventListener("click", () => {
    state.signature = draft;
    localStorage.setItem("meddoc-paraphe", JSON.stringify(draft));
    dialog.close();
    toast("Paraphe personnel enregistré");
    state.pendingDocId = d.id;
    renderApp("verify");
  });
}

/* ============================== DÉMARRAGE ============================== */
(async function boot() {
  try {
    const data = await api("/api/auth/me");
    state.user = data.user;
    await loadShellData();
    renderApp("dashboard");
  } catch {
    renderAuth();
  }
})();
