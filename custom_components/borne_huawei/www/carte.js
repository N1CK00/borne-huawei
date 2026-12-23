// Carte « Borne de recharge » : etat, mode, commandes et plannings.
const MODES = [
  ["pv_surplus", "Solaire", "mdi:solar-power"],
  ["scheduled", "Programmé", "mdi:calendar-clock"],
  ["charge_now", "Immédiat", "mdi:flash"],
];
const ETATS = {
  no_car: "Aucune voiture branchée", standby: "En veille", schedule_waiting: "Attend le planning",
  charging: "En charge", finished: "Charge terminée", fault: "Défaut de la borne",
  order_waiting: "En attente", upgrading: "Mise à jour en cours", starting: "La charge démarre",
  alarm: "Alarme de la borne", pv_waiting: "Attend le soleil", pv_charging: "En charge solaire",
  disabled: "Désactivée",
};
const CHARGE = ["charging", "pv_charging", "starting"];
const ATTEND = ["pv_waiting", "schedule_waiting"];
const min = (t) => { const [h, m] = t.split(":").map(Number); return h * 60 + m; };
const nb = (v, d = 1) => Number(v).toLocaleString("fr-CH", { maximumFractionDigits: d });
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => `&#${c.charCodeAt(0)};`);

const STYLE = `
ha-card{padding:16px;display:flex;flex-direction:column;gap:16px}
.top{display:flex;align-items:center;gap:12px}
.top ha-icon{color:var(--state-icon-color,var(--primary-color));--mdc-icon-size:28px}
.top.on ha-icon{color:var(--sol)}
.etat{flex:1;min-width:0}
.etat b{display:block;font-size:16px;font-weight:500}
.etat span{color:var(--secondary-text-color);font-size:14px}
.kw{font-size:24px;font-weight:500;white-space:nowrap;font-variant-numeric:tabular-nums}
.kw small{font-size:14px;font-weight:400;color:var(--secondary-text-color)}
:host{--sol:var(--energy-solar-color,#ff9800);--res:var(--energy-grid-consumption-color,#488fc2)}
.seg{display:grid;grid-template-columns:repeat(3,1fr);gap:4px;background:var(--secondary-background-color);border-radius:12px;padding:4px}
button{font:inherit;color:inherit;border:0;background:none;cursor:pointer;border-radius:9px;min-height:44px}
button:focus-visible,input:focus-visible,select:focus-visible{outline:2px solid var(--primary-color);outline-offset:1px}
button:disabled{opacity:.45;cursor:default}
.seg button{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:2px;font-size:13px;padding:6px 2px}
.seg button ha-icon{--mdc-icon-size:20px}
.seg .sel{background:var(--card-background-color);box-shadow:0 1px 3px rgba(0,0,0,.2);font-weight:500}
.row{display:flex;gap:8px;flex-wrap:wrap}
.b{flex:1;padding:0 14px;background:var(--secondary-background-color);font-weight:500;white-space:nowrap}
.b.p{background:var(--primary-color);color:var(--text-primary-color,#fff)}
.lien{color:var(--primary-color);padding:0;font-weight:500}
.h{display:flex;align-items:center;justify-content:space-between;min-height:44px}
.h b{font-weight:500;font-size:16px}
.jour{position:relative;height:28px;border-radius:8px;overflow:hidden;background:var(--secondary-background-color)}
.jour i{position:absolute;top:0;bottom:0}
.solaire{background:var(--sol)}.normale{background:var(--res)}
.jour u{position:absolute;top:0;bottom:0;width:2px;background:var(--primary-text-color)}
.ech{display:flex;justify-content:space-between;font-size:12px;color:var(--secondary-text-color);margin-top:4px;font-variant-numeric:tabular-nums}
.off .jour{opacity:.4}
ul{list-style:none;margin:0;padding:0}
li{display:flex;align-items:center;gap:10px;min-height:40px;font-variant-numeric:tabular-nums}
li .d{width:10px;height:10px;border-radius:50%;flex:none}
li .m{flex:1}
li .k{color:var(--secondary-text-color)}
.ed{border:1px solid var(--divider-color);border-radius:12px;padding:12px;display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-bottom:10px}
label{display:flex;flex-direction:column;gap:4px;font-size:12px;color:var(--secondary-text-color);min-width:0}
input,select{font:inherit;font-size:16px;color:var(--primary-text-color);background:var(--secondary-background-color);border:0;border-radius:8px;height:44px;padding:0 10px;width:100%;box-sizing:border-box;min-width:0}
.ed .sup{grid-column:1/-1;color:var(--error-color);justify-self:start;padding:0 4px}
.msg{padding:10px 12px;border-radius:10px;font-size:14px;background:var(--secondary-background-color)}
.msg.err{border-left:4px solid var(--error-color)}.msg.av{border-left:4px solid var(--warning-color)}
.note{font-size:13px;color:var(--secondary-text-color)}
`;

class BorneHuaweiCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._occupe = null; this._msg = null; this._edit = null;
    this.shadowRoot.addEventListener("click", (e) => this._clic(e));
    this.shadowRoot.addEventListener("change", (e) => this._champ(e));
  }
  setConfig(config) { this._config = config; }
  static getStubConfig() { return {}; }
  getCardSize() { return 7; }
  getGridOptions() { return { columns: 12, min_columns: 6 }; }

  set hass(hass) {
    this._hass = hass;
    if (!this._ids || !this._ids.plans) {
      this._ids = {};
      for (const e of Object.values(hass.entities || {}))
        if (e.platform === "borne_huawei") this._ids[e.translation_key] = e.entity_id;
    }
    const cle = JSON.stringify(Object.values(this._ids).map((id) => [hass.states[id]?.state, hass.states[id]?.last_updated]));
    // Pendant une saisie, on ne redessine pas sous les doigts.
    if (cle !== this._cle && !this._edit) { this._cle = cle; this._dessine(); }
  }
  connectedCallback() { this._t = setInterval(() => { if (!this._edit) this._dessine(); }, 60000); }
  disconnectedCallback() { clearInterval(this._t); }

  _s(k) { return this._hass?.states[this._ids[k]]; }
  _v(k) { const s = this._s(k)?.state; return s === undefined || s === "unknown" || s === "unavailable" ? null : s; }

  /* Creneau en cours et suivant, pour dire ce que la borne va faire. */
  _creneaux(liste) {
    const n = new Date(), m = n.getHours() * 60 + n.getMinutes();
    const cours = liste.find((c) => (m - min(c.debut) + 1440) % 1440 <= (min(c.fin) - min(c.debut) + 1440) % 1440);
    const suite = liste.filter((c) => c !== cours).sort((x, y) => (min(x.debut) - m + 1440) % 1440 - (min(y.debut) - m + 1440) % 1440)[0];
    return [cours, suite];
  }
  _explique(mode, etat, a) {
    const max = `${nb(a.puissance_max)} kW`, seuil = this._v("pv_start");
    if (etat === "no_car") return "Branche la voiture pour charger.";
    if (mode === "charge_now") return `Charge tout de suite, jusqu'à ${max}, même sur le réseau.`;
    if (mode === "pv_surplus") return `Charge seulement au soleil${seuil ? `, dès ${nb(seuil)} kW de surplus` : ""}.`;
    if (mode !== "scheduled") return "";
    const [cours, suite] = this._creneaux(a.creneaux || []);
    const nom = (c) => (c.mode === "solaire" ? "au soleil" : "normale");
    const apres = suite ? ` Ensuite, charge ${nom(suite)} dès ${suite.debut}.` : "";
    return cours ? `Charge ${nom(cours)} jusqu'à ${cours.fin}.${apres}` : `Aucun créneau en cours.${apres}`;
  }

  /* « Démarrage » qui dure : la borne propose la charge mais rien ne passe. */
  _bloque(etat, kw) {
    const s = this._s("status");
    if (etat !== "starting" || kw > 0.3 || !s?.last_changed || Date.now() - new Date(s.last_changed) < 60000) return "";
    const phases = (this._config?.phases || []).map((id) => Math.abs(Number(this._hass.states[id]?.state))).filter(Number.isFinite);
    const pire = phases.length ? Math.max(...phases) : null;
    const nom = pire === null ? "" : ` En ce moment, la phase la plus chargée est à ${nb(pire / 1000)} kW (environ ${nb(pire / 230, 0)} A${this._v("breaker") ? `, pour une limite de ${nb(this._v("breaker"), 0)} A` : ""}).`;
    return `La borne est prête mais la charge ne passe pas. Souvent, la maison consomme trop sur une phase et la puissance dynamique fait patienter la borne.${nom} Si ça dure, vérifie la voiture et le câble.`;
  }

  _barre(creneaux) {
    const morceaux = [];
    for (const c of creneaux) {
      if (!/^\d\d:\d\d/.test(c.debut) || !/^\d\d:\d\d/.test(c.fin)) continue;
      const a = min(c.debut), b = min(c.fin) + 1;
      const parts = b > a ? [[a, b]] : [[a, 1440], [0, b]];
      for (const [x, y] of parts)
        morceaux.push(`<i class="${c.mode === "solaire" ? "solaire" : "normale"}" style="left:${x / 14.4}%;width:${(y - x) / 14.4}%"></i>`);
    }
    const n = new Date();
    return `<div class="jour" role="img" aria-label="Créneaux sur 24 heures">${morceaux.join("")}<u style="left:${(n.getHours() * 60 + n.getMinutes()) / 14.4}%"></u></div>
      <div class="ech"><span>0 h</span><span>6 h</span><span>12 h</span><span>18 h</span><span>24 h</span></div>`;
  }

  _dessine() {
    if (!this._hass) return;
    const plans = this._s("plans");
    if (!plans || plans.state === "unavailable") {
      this.shadowRoot.innerHTML = `<style>${STYLE}</style><ha-card><div class="top"><ha-icon icon="mdi:ev-station"></ha-icon><div class="etat"><b>Borne injoignable</b><span>La borne suit toujours ses plannings. Regarde Paramètres, puis Appareils et services.</span></div></div></ha-card>`;
      return;
    }
    const a = plans.attributes, mode = this._v("mode"), etat = this._v("status");
    const kw = Number(this._v("power") || 0), kwh = this._v("session_energy");
    const occupe = this._occupe, dis = occupe ? "disabled" : "";
    const detail = occupe || (etat !== "no_car" && kwh !== null ? `${nb(kwh)} kWh pour cette session` : "");
    const creneaux = this._edit || a.creneaux || [];
    const enCharge = CHARGE.includes(etat);
    // En « Programmé », démarrer passerait outre le planning.
    const peutDemarrer = etat === null || (mode !== "scheduled" && etat !== "no_car" && !enCharge && !ATTEND.includes(etat));
    const peutArreter = etat === null || enCharge;
    const bloque = this._bloque(etat, kw);
    const horsSoleil = etat === "charging" && (mode === "pv_surplus" || (mode === "scheduled" && this._creneaux(a.creneaux || [])[0]?.mode === "solaire"));
    let bas;
    if (this._edit) {
      bas = `<div><div class="h"><b>Modifier les plannings</b></div>${this._barre(creneaux)}</div><div>${creneaux.map((c, i) => `
        <div class="ed" data-i="${i}">
          <label>Début<input type="time" name="debut" value="${esc(c.debut)}" ${dis}></label>
          <label>Fin<input type="time" name="fin" value="${esc(c.fin)}" ${dis}></label>
          <label>Mode<select name="mode" ${dis}><option value="solaire" ${c.mode === "solaire" ? "selected" : ""}>Solaire</option><option value="normale" ${c.mode === "normale" ? "selected" : ""}>Normale</option></select></label>
          <label>Puissance max (kW)<input type="number" inputmode="decimal" name="puissance" step="0.1" min="${a.puissance_min}" max="${a.puissance_max}" value="${esc(c.puissance)}" ${dis}></label>
          ${c.tous_les_jours === false ? `<span class="note" style="grid-column:1/-1">Certains jours seulement (réglés dans l'app FusionSolar)</span>` : ""}
          ${creneaux.length > 1 ? `<button class="sup" data-a="suppr" ${dis}>Supprimer ce créneau</button>` : ""}
        </div>`).join("")}
        ${creneaux.length < 8 ? `<button class="lien" data-a="ajout" ${dis}>Ajouter un créneau</button>` : ""}
        <div class="row" style="margin-top:8px"><button class="b" data-a="annule" ${dis}>Annuler</button><button class="b p" data-a="enregistre" ${dis}>${occupe ? "Enregistrement…" : "Enregistrer"}</button></div></div>`;
    } else {
      bas = `<div class="${a.actif ? "" : "off"}"><div class="h"><b>Plannings</b><button class="lien" data-a="modifie" ${dis}>Modifier</button></div>
        ${this._barre(creneaux)}
        <ul style="margin-top:8px">${creneaux.map((c) => `<li><span class="d ${c.mode === "solaire" ? "solaire" : "normale"}"></span><span>${esc(c.debut)} – ${esc(c.fin)}</span><span class="m">${c.mode === "solaire" ? "Solaire" : "Normale"}</span><span class="k">${nb(c.puissance)} kW</span></li>`).join("")}</ul>
        ${a.actif ? "" : `<div class="note">Les plannings sont en pause. Choisis « Programmé » pour les suivre.</div>`}
        ${a.derniere_copie ? `<button class="lien" data-a="restaure" ${dis}>${this._sur ? "Confirmer : remettre les anciens plannings" : "Annuler la dernière modification"}</button>` : ""}</div>`;
    }
    const d = a.decalage_minutes;
    this.shadowRoot.innerHTML = `<style>${STYLE}</style><ha-card>
      <div class="top ${kw > 0 ? "on" : ""}"><ha-icon icon="mdi:ev-station"></ha-icon><div class="etat"><b>${bloque ? "En attente de puissance" : ETATS[etat] || "Borne de recharge"}</b><span aria-live="polite">${esc(detail)}</span></div><div class="kw">${nb(kw)} <small>kW</small></div></div>
      ${this._msg ? `<div class="msg err" role="alert">${esc(this._msg)}</div>` : ""}
      ${this._edit ? "" : `<div class="seg">${MODES.map(([k, n, ic]) => `<button data-a="mode" data-m="${k}" class="${mode === k ? "sel" : ""}" aria-pressed="${mode === k}" ${dis}><ha-icon icon="${ic}"></ha-icon>${n}</button>`).join("")}</div>
      <div class="note">${esc(this._explique(mode, etat, a))}</div>
      ${bloque ? `<div class="msg av">${esc(bloque)}</div>` : ""}
      ${horsSoleil ? `<div class="msg av">La borne charge en ce moment sans attendre le soleil. Appuie sur « Arrêter »${mode === "pv_surplus" ? ", puis sur « Démarrer »," : ""} pour revenir au solaire.</div>` : ""}
      <div class="row"><button class="b" data-a="start" ${dis || (peutDemarrer ? "" : "disabled")}>Démarrer</button><button class="b" data-a="stop" ${dis || (peutArreter ? "" : "disabled")}>Arrêter</button></div>
      ${d ? `<div class="msg av">Avec le changement d'heure, tes créneaux se sont décalés de ${Math.abs(d)} minutes.<br><button class="lien" data-a="recale" ${dis}>Remettre les bons horaires</button></div>` : ""}`}
      ${bas}</ha-card>`;
  }

  _champ(e) {
    const bloc = e.target.closest(".ed"); if (!bloc || !this._edit) return;
    const c = this._edit[+bloc.dataset.i];
    c[e.target.name] = e.target.name === "puissance" ? e.target.value.replace(",", ".") : e.target.value;
    const j = this.shadowRoot.querySelector(".jour"), neuf = document.createElement("div");
    neuf.innerHTML = this._barre(this._edit); j.replaceWith(neuf.firstElementChild);
  }

  async _fais(texte, action) {
    this._occupe = texte; this._msg = null; this._dessine();
    let ok = false;
    try { await action(); ok = true; } catch (err) { this._msg = err?.message || "La modification a échoué"; }
    this._occupe = null;
    if (ok) this._edit = null;
    this._dessine();
  }

  _clic(e) {
    const b = e.target.closest("button"); if (!b || b.disabled) return;
    const act = b.dataset.a, h = this._hass, a = this._s("plans")?.attributes;
    const sur = this._sur; this._sur = false;
    const svc = (nom, data = {}) => h.callService("borne_huawei", nom, data);
    if (act === "mode") {
      if (b.dataset.m === this._v("mode")) return;
      this._fais("Changement de mode, 10 à 30 secondes", () => h.callService("select", "select_option", { entity_id: this._ids.mode, option: b.dataset.m }));
    } else if (act === "start" || act === "stop") {
      this._fais(act === "start" ? "Démarrage de la charge" : "Arrêt de la charge", () => h.callService("button", "press", { entity_id: this._ids[act] }));
    } else if (act === "recale") this._fais("Correction des horaires", () => svc("realign_schedule"));
    else if (act === "restaure") {
      if (sur) this._fais("Retour aux anciens plannings", () => svc("restore_schedule"));
      else { this._sur = true; this._dessine(); }
    } else if (act === "modifie") {
      this._edit = a.creneaux.map((c) => ({ ...c })); this._ver = a.version; this._msg = null; this._dessine();
    } else if (act === "annule") { this._edit = null; this._msg = null; this._dessine(); }
    else if (act === "ajout") {
      const f = this._edit[this._edit.length - 1];
      this._edit.push({ id: null, debut: f ? f.fin : "22:00", fin: "", mode: "normale", puissance: a.puissance_max }); this._dessine();
    } else if (act === "suppr") { this._edit.splice(+b.closest(".ed").dataset.i, 1); this._dessine(); }
    else if (act === "enregistre") {
      if (this._edit.some((c) => !c.debut || !c.fin || c.puissance === "")) {
        this._msg = "Remplis le début, la fin et la puissance de chaque créneau"; this._dessine(); return;
      }
      const slots = this._edit.map((c) => ({ id: c.id, debut: c.debut, fin: c.fin, mode: c.mode, puissance: Number(c.puissance) }));
      this._fais("Enregistrement chez Huawei, environ 10 secondes", () => svc("set_schedule", { slots, version: this._ver }));
    }
  }
}
if (!customElements.get("borne-huawei-card")) {
  customElements.define("borne-huawei-card", BorneHuaweiCard);
  (window.customCards = window.customCards || []).push({ type: "borne-huawei-card", name: "Borne de recharge", description: "Mode, commandes et plannings de la borne Huawei" });
}
