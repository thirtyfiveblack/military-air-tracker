const DOMAIN = "military_air_tracker";
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

class MilitaryAirCard extends HTMLElement {
  setConfig(config) {
    this._config = { top: 10, ...config };
    this._days = 1;
    this._stat = `${DOMAIN}:total`;
    this._label = "Total";
    this._history = [];
    if (!this.shadowRoot) {
      this.attachShadow({ mode: "open" });
      this.shadowRoot.addEventListener("click", (e) => {
        const el = e.target.closest("[data-stat],[data-days]");
        if (!el) return;
        if (el.dataset.days) this._days = Number(el.dataset.days);
        else { this._stat = el.dataset.stat; this._label = el.dataset.label; }
        this._load();
      });
    }
  }

  set hass(hass) {
    this._hass = hass;
    const states = Object.values(hass.states).filter((s) => s.attributes.mat_role);
    const air = states.find((s) => s.attributes.mat_role === "airborne");
    const alerts = states.filter((s) => s.attributes.mat_role === "alert");
    const key = [air, ...alerts].map((s) => s && s.last_updated).join();
    if (key === this._key) return;
    this._key = key;
    this._air = air;
    this._alerts = alerts.flatMap((s) => s.attributes.aircraft || []);
    this._load();
  }

  async _load() {
    const request = (this._request = (this._request || 0) + 1);
    this._render();
    const result = await this._hass.callWS({
      type: "recorder/statistics_during_period",
      start_time: new Date(Date.now() - this._days * 864e5).toISOString(),
      statistic_ids: [this._stat],
      period: this._days > 7 ? "day" : "hour",
      types: ["mean"],
    });
    if (request !== this._request) return;
    this._history = result[this._stat] || [];
    this._render();
  }

  _chart() {
    const points = this._history;
    if (points.length < 2) return `<p class="dim">History appears after two hours of data.</p>`;
    const max = Math.max(1, ...points.map((p) => p.mean));
    const t0 = +new Date(points[0].start);
    const span = +new Date(points[points.length - 1].start) - t0 || 1;
    const line = points.map((p) =>
      `${((new Date(p.start) - t0) / span) * 300},${78 - (p.mean / max) * 74}`).join(" ");
    return `<svg viewBox="0 0 300 80" preserveAspectRatio="none"><polyline points="${line}"/></svg>
      <div class="dim">Peak average ${Math.round(max)}</div>`;
  }

  _rows(title, list) {
    const max = Math.max(1, ...list.map((r) => r.count));
    const rows = list.slice(0, this._config.top).map((r) => {
      const label = r.name || r.code;
      return `<button class="row" data-stat="${esc(r.statistic)}" data-label="${esc(label)}">
        <span class="bar" style="width:${(r.count / max) * 100}%"></span>
        <span class="name">${esc(label)}</span><span>${Number(r.count)}</span></button>`;
    }).join("");
    return `<section><h3>${title}</h3>${rows || '<p class="dim">None</p>'}</section>`;
  }

  _render() {
    const a = this._air?.attributes;
    const alerts = (this._alerts || []).map((x) =>
      `<a class="alert" href="${esc(x.url)}" target="_blank" rel="noopener">
        <b>${esc(x.kind.replace("_", " "))}</b> ${esc(x.callsign || x.registration || x.hex)}
        ${esc(x.type)} ${esc(x.country)} ${esc(x.squawk)}</a>`).join("");
    const ranges = [[1, "24h"], [7, "7d"], [30, "30d"]].map(([d, t]) =>
      `<button class="chip ${d === this._days ? "on" : ""}" data-days="${d}">${t}</button>`).join("");
    this.shadowRoot.innerHTML = `<style>
      ha-card{padding:16px} h2,h3{margin:0 0 8px;font-weight:500} h3{font-size:1em}
      .dim{color:var(--secondary-text-color);font-size:.85em}
      .grid{display:grid;gap:16px;grid-template-columns:repeat(auto-fit,minmax(220px,1fr))}
      button{font:inherit;color:inherit;background:none;border:0;cursor:pointer}
      .row{position:relative;display:flex;justify-content:space-between;width:100%;padding:4px 6px}
      .bar{position:absolute;left:0;top:2px;bottom:2px;background:var(--primary-color);opacity:.18;border-radius:4px}
      .chip{border-radius:12px;padding:2px 10px}.chip.on{background:var(--primary-color);color:var(--text-primary-color)}
      .alert{display:block;padding:6px 8px;margin-bottom:4px;border-radius:6px;border:1px solid var(--error-color);color:inherit;text-decoration:none}
      svg{width:100%;height:100px} polyline{fill:none;stroke:var(--primary-color);stroke-width:2;vector-effect:non-scaling-stroke}
    </style><ha-card>${!a ? "Military Air Tracker has no data yet." : `
      <h2>${Number(this._air.state) || 0} military aircraft airborne</h2>
      <p class="dim">Updated ${esc(new Date(a.last_update).toLocaleTimeString())}</p>
      ${alerts}
      <div><button class="chip" data-stat="${DOMAIN}:total" data-label="Total">Total</button>${ranges}
        <span class="dim">${esc(this._label)}</span>${this._chart()}</div>
      <div class="grid">${this._rows("By country", a.by_country)}${this._rows("By type", a.by_type)}</div>`}
    </ha-card>`;
  }

  getCardSize() { return 10; }
}

if (!customElements.get("military-air-card")) {
  customElements.define("military-air-card", MilitaryAirCard);
  (window.customCards = window.customCards || []).push({
    type: "military-air-card", name: "Military Air Tracker",
    description: "Military aircraft by country and type, with alerts",
  });
}
