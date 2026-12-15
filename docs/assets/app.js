/* CEODOS Metabolic Explorer: a static, dependency-free page.
 * Data files call CEODOS.receive(kind, payload); they are plain <script>s so
 * the page also works when opened from disk (file://). */
(function () {
  "use strict";

  // ------------------------------------------------------------------ data
  const store = { catalog: null, models: {}, products: {} };
  const waiting = { model: {}, products: {} };
  const app = document.getElementById("app");
  const tooltip = document.getElementById("tooltip");
  const mediumSelect = document.getElementById("medium");

  window.CEODOS = {
    receive(kind, payload) {
      if (kind === "catalog") {
        store.catalog = payload;
        init();
      } else if (kind === "model") {
        store.models[payload.id] = payload;
        (waiting.model[payload.id] || []).forEach((f) => f(payload));
        delete waiting.model[payload.id];
      } else if (kind === "products") {
        store.products[payload.medium] = payload;
        (waiting.products[payload.medium] || []).forEach((f) => f(payload));
        delete waiting.products[payload.medium];
      }
    },
  };

  function load(kind, key, src) {
    const cache = kind === "model" ? store.models : store.products;
    if (cache[key]) return Promise.resolve(cache[key]);
    return new Promise((resolve, reject) => {
      const first = !waiting[kind][key];
      (waiting[kind][key] = waiting[kind][key] || []).push(resolve);
      if (!first) return;
      const s = document.createElement("script");
      s.src = src;
      s.onerror = () => { delete waiting[kind][key]; reject(new Error("Could not load " + src)); };
      document.head.appendChild(s);
    });
  }
  const loadModel = (id) => load("model", id, "data/models/" + encodeURIComponent(id) + ".js");
  const loadProducts = (m) => load("products", m, "data/products/" + encodeURIComponent(m) + ".js");

  // ------------------------------------------------------------------ helpers
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  function fmt(x, digits = 3) {
    if (x == null || Number.isNaN(x)) return "–";
    if (x === 0) return "0";
    const a = Math.abs(x);
    if (a < 1e-3) return x.toExponential(1).replace("e-", "e−");
    if (a >= 1000) return Math.round(x).toLocaleString("en-US");
    return String(Number(x.toPrecision(digits)));
  }
  const pct = (x) => (x == null ? "–" : x >= 1 ? "100 %" : x <= 0 ? "0 %" : (Math.floor(x * 1000) / 10).toFixed(1) + " %");
  const RECON = { complete: "gap-filled on the complete ocean medium", ls2n: "gap-filled on the LS2N medium" };
  const cname = (k) => (store.catalog.compounds[k] || [k])[0];
  const cformula = (k) => (store.catalog.compounds[k] || ["", ""])[1] || "";
  const seed = (k) => `<a class="mono" href="https://modelseed.org/biochem/compounds/${esc(k)}" target="_blank" rel="noopener" title="ModelSEED">${esc(k)}</a>`;
  const productLink = (k) => `<a href="${href("product", k)}">${esc(cname(k))}</a>`;
  const modelLink = (id) => `<a href="${href("model", id)}">${esc(id)}</a>`;
  const media = () => store.catalog.media;
  const mediumIndex = (m) => media().findIndex((x) => x.id === m);
  const mediumById = (m) => media().find((x) => x.id === m);
  const nModels = () => store.catalog.models.length;

  function downloadCsv(name, header, rows) {
    const q = (v) => (v == null ? "" : /[",\n]/.test(String(v)) ? '"' + String(v).replace(/"/g, '""') + '"' : String(v));
    const text = [header, ...rows].map((r) => r.map(q).join(",")).join("\n") + "\n";
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([text], { type: "text/csv" }));
    a.download = name;
    document.body.appendChild(a);
    a.click();
    setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 0);
  }

  // ------------------------------------------------------------------ routing
  const DEFAULT_MEDIUM = "complete_light_oxic";
  let state = { view: "models", id: "", m: "" };
  function parseHash() {
    const h = location.hash.replace(/^#\/?/, "");
    const [path, query] = h.split("?");
    const parts = (path || "").split("/").map(decodeURIComponent);
    const params = new URLSearchParams(query || "");
    return { view: parts[0] || "models", id: parts[1] || "", m: params.get("m") || "" };
  }
  function href(view, id, m) {
    return "#/" + view + (id ? "/" + encodeURIComponent(id) : "") + "?m=" + encodeURIComponent(m || state.m);
  }
  function go(view, id, m) { location.hash = href(view, id, m); }
  function setMedium(m) { go(state.view, state.id, m); }

  function init() {
    const c = store.catalog;
    const groups = {};
    c.media.forEach((m) => { (groups[m.base] = groups[m.base] || []).push(m); });
    mediumSelect.innerHTML = Object.keys(groups).map((b) =>
      `<optgroup label="${b === "complete" ? "Complete ocean medium" : "LS2N minimal marine medium"}">` +
      groups[b].map((m) => `<option value="${m.id}">${esc(m.short)}</option>`).join("") + "</optgroup>").join("");
    mediumSelect.addEventListener("change", () => setMedium(mediumSelect.value));
    document.getElementById("footer").innerHTML =
      `Models: <code>mathomics/tara_chile_metabolic_models</code> ${c.models_commit ? "commit <code>" + esc(c.models_commit.slice(0, 8)) + "</code>, " : ""}` +
      `<code>curated_final</code> (complete_medium and LS2N_medium) · results generated ${esc(c.generated)} · <a href="#/methods">methods</a>`;
    try { localStorage.removeItem("ceodos-medium"); } catch (e) { /* earlier versions remembered the medium */ }
    window.addEventListener("hashchange", route);
    route();
  }

  function route() {
    const s = parseHash();
    // A link without ?m keeps the medium chosen in this visit; a new visit starts on the default.
    if (!mediumById(s.m)) s.m = mediumById(state.m) ? state.m : mediumById(DEFAULT_MEDIUM) ? DEFAULT_MEDIUM : media()[0].id;
    const sameView = s.view === state.view && s.id === state.id;
    const mediumChanged = s.m !== state.m;
    state = s;
    mediumSelect.value = s.m;
    document.querySelectorAll("#tabs a").forEach((a) => {
      const v = a.dataset.view;
      a.classList.toggle("active", v === s.view || (v === "models" && s.view === "model") || (v === "products" && s.view === "product"));
      a.href = href(v, "");
    });
    hideTip();
    if (sameView && !mediumChanged) return;
    if (!sameView) window.scrollTo(0, 0);
    const views = { models: viewModels, model: viewModel, media: viewMedia, products: viewProducts, product: viewProduct, methods: viewMethods };
    (views[s.view] || viewModels)();
  }

  // ------------------------------------------------------------------ table component
  function table(container, opts) {
    // opts: columns [{key,label,num,html(row),value(row)}], rows, sort, dir, rowHref(row), empty
    let sort = opts.sort;
    let dir = opts.dir || ((opts.columns.find((c) => c.key === sort) || {}).num ? "desc" : "asc");
    const wrap = document.createElement("div");
    wrap.className = "table-wrap";
    container.appendChild(wrap);
    function draw(rows) {
      const col = opts.columns.find((c) => c.key === sort);
      if (col) {
        const val = col.value || ((r) => r[col.key]);
        const sign = dir === "asc" ? 1 : -1;
        rows = rows.slice().sort((a, b) => {
          const x = val(a), y = val(b);
          if (x == null && y == null) return 0;
          if (x == null) return 1;
          if (y == null) return -1;
          return (typeof x === "string" ? x.localeCompare(y) : x - y) * sign;
        });
      }
      const head = opts.columns.map((c) =>
        `<th class="sortable${c.num ? " num" : ""}${c.key === sort ? " sorted" + (dir === "asc" ? " asc" : "") : ""}" data-key="${c.key}" title="${esc(c.title || "Sort")}">${c.label}</th>`).join("");
      const body = rows.length ? rows.map((r) => {
        const link = opts.rowHref ? opts.rowHref(r) : "";
        return `<tr${link ? ` class="link" data-href="${esc(link)}"` : ""}>` + opts.columns.map((c) =>
          `<td class="${c.num ? "num" : ""}${c.wrap ? " wrap" : ""}">${c.html ? c.html(r) : esc(r[c.key])}</td>`).join("") + "</tr>";
      }).join("") : `<tr><td colspan="${opts.columns.length}" class="empty">${opts.empty || "Nothing to show."}</td></tr>`;
      wrap.innerHTML = `<table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`;
      return rows;
    }
    let current = opts.rows;
    let shown = draw(current);
    wrap.addEventListener("click", (e) => {
      const th = e.target.closest("th.sortable");
      if (th) {
        const key = th.dataset.key;
        const col = opts.columns.find((c) => c.key === key);
        if (sort === key) dir = dir === "asc" ? "desc" : "asc";
        else { sort = key; dir = col.num ? "desc" : "asc"; }
        shown = draw(current);
        return;
      }
      if (e.target.closest("a")) return;
      const tr = e.target.closest("tr[data-href]");
      if (tr) location.hash = tr.dataset.href;
    });
    return {
      update(rows) { current = rows; shown = draw(rows); },
      shown: () => shown,
    };
  }

  // ------------------------------------------------------------------ tooltip
  function showTip(html, ev) {
    tooltip.innerHTML = html;
    tooltip.style.display = "block";
    const pad = 14, w = tooltip.offsetWidth, h = tooltip.offsetHeight;
    let x = ev.clientX + pad, y = ev.clientY + pad;
    if (x + w > window.innerWidth - 8) x = ev.clientX - w - pad;
    if (y + h > window.innerHeight - 8) y = ev.clientY - h - pad;
    tooltip.style.left = x + "px";
    tooltip.style.top = y + "px";
  }
  function hideTip() { tooltip.style.display = "none"; }

  // ------------------------------------------------------------------ catalog accessors
  const F = 9, NF = 6; // first per-medium column, fields per medium
  function rowsFor(m) {
    const k = mediumIndex(m), c = mediumById(m).base === "ls2n" ? 6 : 3;
    return store.catalog.models.map((r) => ({
      id: r[0], domain: r[1], n_samples: r[2], n_reactions: r[c], n_genes: r[c + 1], n_exchanges: r[c + 2],
      mu: r[F + NF * k], ng: r[F + NF * k + 1], g20: r[F + NF * k + 2], minimal: r[F + NF * k + 3], nmin: r[F + NF * k + 4], essential: r[F + NF * k + 5],
    }));
  }

  // ------------------------------------------------------------------ view: models
  const modelsUi = { q: "", domain: "", grows: false };
  function viewModels() {
    const m = state.m, med = mediumById(m);
    const all = rowsFor(m);
    const maxMu = Math.max(...all.map((r) => r.mu || 0)) || 1;
    const nGrow = all.filter((r) => r.mu > store.catalog.settings.growth_tol).length;
    const nArch = all.filter((r) => r.domain === "Archaea").length;
    app.innerHTML = `
      <div class="page-head"><h2>Models</h2><p>${nModels().toLocaleString("en-US")} genome-scale models, one per MAG · values for <b>${esc(med.label)}</b></p></div>
      <div class="panel"><div class="stats">
        <div class="stat"><div class="k">Models</div><div class="v">${nModels().toLocaleString("en-US")}</div></div>
        <div class="stat"><div class="k">Archaea / Bacteria</div><div class="v">${nArch} <small>/</small> ${nModels() - nArch}</div></div>
        <div class="stat"><div class="k">Grow in this medium</div><div class="v">${nGrow.toLocaleString("en-US")} <small>(${Math.round(100 * nGrow / nModels())} %)</small></div></div>
        <div class="stat"><div class="k">Median µmax of those that grow</div><div class="v">${fmt(med.median_mu)} <small>h⁻¹</small></div></div>
      </div></div>
      <div class="panel">
        <div class="controls">
          <input type="search" id="q" placeholder="Search MAG ID (e.g. MMC_B0001)" value="${esc(modelsUi.q)}">
          <select id="domain"><option value="">All domains</option><option>Archaea</option><option>Bacteria</option></select>
          <label><input type="checkbox" id="grows"${modelsUi.grows ? " checked" : ""}> Only MAGs that grow</label>
          <button id="csv">Download CSV</button>
          <span class="count" id="count"></span>
        </div>
        <div id="tbl"></div>
        <p class="hint">Reactions and genes are those of the reconstruction used for this medium (${RECON[med.base]}). µmax: maximum specific growth rate of the MAG alone, with the uptake budgets (h⁻¹). Products: candidate products (C, N, P or S compounds and O₂) the MAG can secrete with no growth requirement, or while growing at ≥ ${store.catalog.settings.floor_fraction * 100} % of µmax. Minimal medium: number of medium compounds in the smallest set that supports ${store.catalog.settings.floor_fraction * 100} % of µmax. Essential: compounds without which the MAG cannot grow. Click a row for details.</p>
      </div>`;
    document.getElementById("domain").value = modelsUi.domain;
    const columns = [
      { key: "id", label: "MAG", html: (r) => modelLink(r.id) },
      { key: "domain", label: "Domain" },
      { key: "n_reactions", label: "Reactions", num: true },
      { key: "n_genes", label: "Genes", num: true },
      { key: "n_samples", label: "Samples", num: true, title: `Samples (of ${store.catalog.n_samples}) where the MAG is present` },
      { key: "mu", label: "µmax (h⁻¹)", num: true, html: (r) => `<div class="bar-cell">${fmt(r.mu)}<div class="bar-track"><div class="bar-fill" style="width:${Math.max(0, 100 * (r.mu || 0) / maxMu).toFixed(1)}%"></div></div></div>` },
      { key: "ng", label: "Products · no growth", num: true },
      { key: "g20", label: `Products · ≥${store.catalog.settings.floor_fraction * 100} % µmax`, num: true, html: (r) => fmt(r.g20) },
      { key: "minimal", label: "Minimal medium", num: true, html: (r) => fmt(r.minimal), title: "Compounds in a minimal medium" },
      { key: "nmin", label: "Minimal media", num: true, html: (r) => fmt(r.nmin), title: "Number of different minimal media of that size" },
      { key: "essential", label: "Essential", num: true, html: (r) => fmt(r.essential) },
    ];
    const filtered = () => {
      const q = modelsUi.q.trim().toLowerCase();
      return all.filter((r) => (!q || r.id.toLowerCase().includes(q)) && (!modelsUi.domain || r.domain === modelsUi.domain) &&
        (!modelsUi.grows || r.mu > store.catalog.settings.growth_tol));
    };
    const t = table(document.getElementById("tbl"), { columns, rows: filtered(), sort: "id", dir: "asc", rowHref: (r) => href("model", r.id) });
    const count = () => { document.getElementById("count").textContent = `Showing ${t.shown().length.toLocaleString("en-US")} of ${all.length.toLocaleString("en-US")}`; };
    count();
    const refresh = () => { t.update(filtered()); count(); };
    document.getElementById("q").addEventListener("input", (e) => { modelsUi.q = e.target.value; refresh(); });
    document.getElementById("domain").addEventListener("change", (e) => { modelsUi.domain = e.target.value; refresh(); });
    document.getElementById("grows").addEventListener("change", (e) => { modelsUi.grows = e.target.checked; refresh(); });
    document.getElementById("csv").addEventListener("click", () => {
      downloadCsv(`ceodos_models_${m}.csv`, ["mag", "domain", "reactions", "genes", "samples", "mu_max_per_h", "products_nogrowth", "products_growth20", "minimal_medium_size", "minimal_media", "essential_compounds"],
        t.shown().map((r) => [r.id, r.domain, r.n_reactions, r.n_genes, r.n_samples, r.mu, r.ng, r.g20, r.minimal, r.nmin, r.essential]));
    });
  }

  // ------------------------------------------------------------------ view: model
  function mediumPills(m, detail) {
    return `<div class="pills">` + media().map((x) => {
      const on = detail ? detail.media[x.id].grows : null;
      return `<span class="pill${x.id === m ? " active" : ""}" data-m="${x.id}" title="${esc(x.label)}">` +
        (detail ? `<span class="dot${on ? " on" : ""}" title="${on ? "grows" : "does not grow"}"></span>` : "") + esc(x.short) + "</span>";
    }).join("") + "</div>";
  }
  function bindPills(root) {
    root.querySelectorAll(".pill[data-m]").forEach((p) => p.addEventListener("click", () => setMedium(p.dataset.m)));
  }

  function growthChart(detail, m) {
    const rows = media().map((x) => ({ id: x.id, label: x.short, mu: detail.media[x.id].mu, nb: detail.media[x.id].mu_nobudget }));
    const max = Math.max(...rows.map((r) => r.mu || 0)) || 1;
    const W = 560, rowH = 26, left = 150, right = 70, top = 6;
    const plotW = W - left - right, H = top + rowH * rows.length + 4;
    let s = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Maximum growth rate in each medium">`;
    s += `<line class="grid" x1="${left}" x2="${left}" y1="${top}" y2="${H - 4}"/>`;
    rows.forEach((r, i) => {
      const y = top + i * rowH, w = Math.max(0, plotW * (r.mu || 0) / max);
      if (r.id === m) s += `<rect class="band" x="0" y="${y}" width="${W}" height="${rowH}" rx="4"/>`;
      s += `<text class="label${r.id === m ? " sel" : ""}" x="${left - 8}" y="${y + rowH / 2 + 4}" text-anchor="end">${esc(r.label)}</text>`;
      if (w > 0) s += `<path class="bar" d="M${left},${y + 7}h${Math.max(0, w - 4)}a4,4 0 0 1 4,4v${rowH - 22}a4,4 0 0 1 -4,4h${-Math.max(0, w - 4)}z"/>`;
      s += `<text class="value" x="${left + w + 6}" y="${y + rowH / 2 + 4}">${r.mu > 0 ? fmt(r.mu) : "no growth"}</text>`;
      s += `<rect class="hit" x="0" y="${y}" width="${W}" height="${rowH}" data-i="${i}"/>`;
    });
    s += "</svg>";
    const div = document.createElement("div");
    div.className = "chart";
    div.innerHTML = s;
    div.querySelectorAll(".hit").forEach((el) => {
      const r = rows[+el.dataset.i];
      el.addEventListener("mousemove", (ev) => showTip(`<b>${esc(mediumById(r.id).label)}</b><br>µmax with uptake budgets: <b>${fmt(r.mu, 4)}</b> h⁻¹<br>µmax without budgets: ${fmt(r.nb, 4)} h⁻¹<br><span class="note">Click to select this medium</span>`, ev));
      el.addEventListener("mouseleave", hideTip);
      el.addEventListener("click", () => setMedium(r.id));
    });
    return div;
  }

  function viewModel() {
    const id = state.id;
    app.innerHTML = `<div class="loading">Loading ${esc(id)}…</div>`;
    loadModel(id).then((d) => { if (state.view === "model" && state.id === id) renderModel(d); })
      .catch(() => { app.innerHTML = `<div class="panel">No model called <b>${esc(id)}</b>. <a href="${href("models")}">Back to the list</a>.</div>`; });
  }

  function renderModel(d) {
    const m = state.m, med = mediumById(m), r = d.media[m], S = store.catalog.settings;
    const ids = store.catalog.models.map((x) => x[0]);
    const k = ids.indexOf(d.id);
    const prev = k > 0 ? ids[k - 1] : null, next = k < ids.length - 1 ? ids[k + 1] : null;
    const growsIn = media().filter((x) => d.media[x.id].grows).map((x) => x.short);
    app.innerHTML = `
      <div class="crumbs"><a href="${href("models")}">Models</a> / ${esc(d.id)}
        <span style="float:right">${prev ? `<a href="${href("model", prev)}">← ${esc(prev)}</a>` : ""} ${next ? ` &nbsp; <a href="${href("model", next)}">${esc(next)} →</a>` : ""}</span></div>
      <div class="page-head"><h2>${esc(d.id)}</h2><span class="badge accent">${esc(d.domain)}</span>
        <p>${esc(d.biomass_name)} (<code>${esc(d.biomass)}</code>)</p></div>
      <div class="two-col">
        <div class="panel"><h3>Model</h3><div class="stats">
          <div class="stat"><div class="k">Present in samples</div><div class="v">${d.n_samples} <small>of ${store.catalog.n_samples}</small></div></div>
          <div class="stat"><div class="k">Grows in</div><div class="v">${growsIn.length} <small>of ${media().length} media</small></div></div>
        </div>
        <div class="table-wrap" style="margin-top:12px"><table><thead><tr><th>Reconstruction</th><th class="num">Reactions</th><th class="num">Metabolites</th><th class="num">Genes</th><th class="num">Exchanges</th></tr></thead><tbody>
          ${["complete", "ls2n"].map((b) => { const x = d.reconstructions[b]; return `<tr${b === med.base ? ' style="font-weight:600"' : ""}><td>${esc(RECON[b])}<br><code class="note">${esc(x.folder)}</code></td><td class="num">${x.n_reactions.toLocaleString("en-US")}</td><td class="num">${x.n_metabolites.toLocaleString("en-US")}</td><td class="num">${x.n_genes.toLocaleString("en-US")}</td><td class="num">${x.n_exchanges}</td></tr>`; }).join("")}
        </tbody></table></div>
        <p class="hint">The complete media use the first reconstruction and the LS2N media the second.</p></div>
        <div class="panel"><h3>Maximum specific growth rate (h⁻¹)</h3><div id="chart"></div>
          <p class="hint">MAG alone in each medium, with the gross C, N, P and S uptake budgets; the LS2N media use the reconstruction gap-filled on LS2N. Hover for the rate without budgets.</p></div>
      </div>
      <div class="panel" id="sel">
        <h3>Capacities in the selected medium</h3>
        ${mediumPills(m, d)}
        <p class="note" style="margin-top:0">${esc(med.label)}, reconstruction ${esc(RECON[med.base])}.</p>
        <div class="stats">
          <div class="stat"><div class="k">µmax with budgets</div><div class="v">${r.grows ? fmt(r.mu, 4) : "0"} <small>h⁻¹</small></div></div>
          <div class="stat"><div class="k">µmax without budgets</div><div class="v">${fmt(r.mu_nobudget, 4)} <small>h⁻¹</small></div></div>
          <div class="stat"><div class="k">Essential compounds</div><div class="v">${r.grows ? r.essential.length : "–"}</div></div>
          <div class="stat"><div class="k">Minimal medium</div><div class="v">${r.grows && r.minimal && r.minimal.size != null ? r.minimal.size : "–"} <small>compounds${r.grows && r.minimal && r.minimal.n > 1 ? ` · ${r.minimal.n}${r.minimal.complete ? "" : "+"} minimal media` : ""}</small></div></div>
          <div class="stat"><div class="k">Producible · no growth</div><div class="v">${Object.values(r.products).filter((v) => v[0] != null).length} <small>of ${r.n_candidates}</small></div></div>
          <div class="stat"><div class="k">Producible · ≥${S.floor_fraction * 100} % µmax</div><div class="v">${r.grows ? Object.values(r.products).filter((v) => v[1] != null).length : "–"}</div></div>
        </div>
      </div>
      <div class="panel" id="req"></div>
      <div class="panel" id="prod"></div>`;
    document.getElementById("chart").appendChild(growthChart(d, m));
    bindPills(document.getElementById("sel"));
    renderRequirements(d, r, med);
    renderProducts(d, r, med);
  }

  function renderRequirements(d, r, med) {
    const box = document.getElementById("req"), S = store.catalog.settings;
    if (!r.grows) {
      const others = media().filter((x) => d.media[x.id].grows);
      box.innerHTML = `<h3>Minimal requirements</h3>
        <p><span class="badge warn">No growth</span> ${esc(d.id)} cannot grow alone in the ${esc(med.label.toLowerCase())}, so it has no minimal medium here.</p>
        <p class="note">${others.length ? "It grows in: " + others.map((x) => `<a href="${href("model", d.id, x.id)}">${esc(x.short)}</a>`).join(", ") + "." : "It does not grow in any of the ocean media."}</p>`;
      return;
    }
    const mm = r.minimal || { sets: [], core: [], n: 0 };
    const core = mm.core || [];
    const sets = (mm.sets || []).map((x) => core.concat(x));   // full minimal media
    const nAlt = sets.length;
    const ess = new Set(r.essential);
    const inSets = {};
    sets.forEach((s) => s.forEach((c) => { inSets[c] = (inSets[c] || 0) + 1; }));
    const lowers = Object.keys(r.growth_without).filter((c) => r.growth_without[c] < 0.99);
    const keys = new Set([...Object.keys(inSets), ...r.essential, ...lowers]);
    const rows = [...keys].map((c) => {
      const without = ess.has(c) ? 0 : (c in r.growth_without ? r.growth_without[c] : 1);
      const role = ess.has(c) ? "essential" : inSets[c] === nAlt ? "minimal" : inSets[c] ? "alternative" : "limiting";
      // interchangeable compounds: the most frequent first
      const order = { essential: 0, minimal: 1, alternative: 2, limiting: 3 }[role] + (role === "alternative" ? 0.9 * (1 - inSets[c] / nAlt) : 0);
      return { c, name: cname(c), formula: cformula(c), role, order, sets: inSets[c] || 0, without };
    });
    const roleLabel = {
      essential: `<span class="badge good">✓ Essential</span>`,
      minimal: `<span class="badge accent">In every minimal medium</span>`,
      alternative: `<span class="badge">Interchangeable</span>`,
      limiting: `<span class="badge warn">Lowers µmax</span>`,
    };
    const nCoreExtra = core.filter((c) => !ess.has(c)).length;
    const variable = Object.keys(inSets).filter((c) => inSets[c] < nAlt)
      .sort((a, b) => inSets[b] - inSets[a] || cname(a).localeCompare(cname(b)));
    const howMany = nAlt === 1 ? (mm.complete ? "It is the only minimal medium of that size." : "")
      : mm.complete ? `There are <b>${nAlt}</b> different minimal media of that size (all of them were enumerated).`
      : `At least <b>${nAlt}</b> different minimal media of that size exist (the enumeration stopped at ${mm.stop === "cap" ? `the limit of ${S.min_media_cap}` : "its time limit"}).`;
    box.innerHTML = `<h3>Minimal requirements in the ${esc(med.short)} medium</h3>
      <p class="note">${r.essential.length} essential compounds (without any of them ${esc(d.id)} cannot grow) and minimal media of
      <b>${mm.size != null ? mm.size : "?"}</b> compounds: the smallest sets of medium compounds that still support ${S.floor_fraction * 100} % of µmax. ${howMany}
      ${nAlt > 1 ? `${core.length} compounds are in all of them${nCoreExtra ? ` (${r.essential.length} essential and ${nCoreExtra} more)` : ""}; the other ${variable.length} are <i>interchangeable</i>.` : ""}
      ${mm.status && mm.status !== "optimal" ? `<br><span class="badge warn">The minimal-medium search stopped early (${esc(mm.status)}).</span>` : ""}
      ${mm.verified === false ? `<br><span class="badge warn">A minimal medium failed the LP check.</span>` : ""}</p>
      <div class="chips" style="margin:8px 0 12px">${r.essential.map((c) => `<span class="chip">${esc(cname(c))}<code>${esc(c)}</code></span>`).join("") || '<span class="note">No single compound is essential.</span>'}</div>
      <div id="reqtbl"></div>
      <p class="hint">“Minimal media” counts the minimal media that contain the compound. “Growth without it” is µmax after removing only that compound from the medium, as a fraction of µmax in the full medium. “Lowers µmax” marks compounds outside the minimal media whose removal reduces the maximum growth by more than 1 %.</p>
      ${nAlt > 1 ? `<h4 class="sub">The ${nAlt} minimal media</h4>
      <p class="note">Each row is one minimal medium: the ${core.length} compounds in all of them plus the interchangeable compounds marked ✓.</p>
      <div class="controls"><button id="mmcsv">Download CSV</button><span class="count" id="mmcount"></span></div>
      <div class="table-wrap" id="mmtbl"></div>` : ""}`;
    table(document.getElementById("reqtbl"), {
      columns: [
        { key: "name", label: "Compound", html: (x) => esc(x.name) },
        { key: "c", label: "ID", html: (x) => seed(x.c) },
        { key: "formula", label: "Formula", html: (x) => `<span class="mono">${esc(x.formula)}</span>` },
        { key: "order", label: "Role", html: (x) => roleLabel[x.role] },
        { key: "sets", label: "Minimal media", num: true, html: (x) => (x.sets ? `${x.sets} / ${nAlt}` : "–") },
        { key: "without", label: "Growth without it", num: true, html: (x) => pct(x.without) },
      ],
      rows, sort: "order", dir: "asc",
    });
    if (nAlt > 1) renderMinimalMedia(d, med, sets, variable);
  }

  function renderMinimalMedia(d, med, sets, variable) {
    const wrap = document.getElementById("mmtbl"), LIMIT = 100;
    let all = false;
    const draw = () => {
      const shown = all ? sets : sets.slice(0, LIMIT);
      wrap.innerHTML = `<table class="matrix"><thead><tr><th class="num">#</th>${variable.map((c) =>
        `<th title="${esc(c)}"><span>${esc(cname(c))}</span></th>`).join("")}</tr></thead><tbody>${shown.map((s, i) => {
        const has = new Set(s);
        return `<tr><td class="num">${i + 1}</td>${variable.map((c) => `<td class="${has.has(c) ? "on" : ""}">${has.has(c) ? "✓" : ""}</td>`).join("")}</tr>`;
      }).join("")}</tbody></table>`;
      const count = document.getElementById("mmcount");
      count.innerHTML = sets.length > LIMIT && !all
        ? `Showing ${LIMIT} of ${sets.length} · <a href="javascript:void 0" id="mmall">show all</a>` : `${sets.length} minimal media`;
      const more = document.getElementById("mmall");
      if (more) more.addEventListener("click", () => { all = true; draw(); });
    };
    draw();
    document.getElementById("mmcsv").addEventListener("click", () =>
      downloadCsv(`${d.id}_${med.id}_minimal_media.csv`, ["minimal_medium", "compound", "name"],
        sets.flatMap((s, i) => s.map((c) => [i + 1, c, cname(c)]))));
  }

  function renderProducts(d, r, med) {
    const box = document.getElementById("prod"), S = store.catalog.settings;
    const rows = Object.entries(r.products).map(([c, v]) => ({ c, name: cname(c), formula: cformula(c), ng: v[0], g20: v[1], gmax: v[2] }));
    box.innerHTML = `<h3>Producible products in the ${esc(med.short)} medium</h3>
      <div class="controls"><input type="search" id="pq" placeholder="Filter products"><button id="pcsv">Download CSV</button><span class="count" id="pcount"></span></div>
      <div id="ptbl"></div>
      <p class="hint">Maximum secretion rate (mmol gDW⁻¹ h⁻¹) of each candidate product by the MAG alone, with the uptake budgets: with no growth requirement, while growing at ≥ ${S.floor_fraction * 100} % of µmax, and at µmax. Candidates are the exchanged compounds with C, N, P or S, and O₂; “–” means not producible in that condition. ${rows.length} of ${r.n_candidates} candidates are producible.${r.grows ? "" : ` ${esc(d.id)} cannot grow in this medium, so only the no-growth maxima exist.`}</p>`;
    const columns = [
      { key: "name", label: "Product", html: (x) => productLink(x.c) },
      { key: "c", label: "ID", html: (x) => seed(x.c) },
      { key: "formula", label: "Formula", html: (x) => `<span class="mono">${esc(x.formula)}</span>` },
      { key: "ng", label: "No growth", num: true, html: (x) => fmt(x.ng) },
    ];
    if (r.grows) {
      columns.push({ key: "g20", label: `≥${S.floor_fraction * 100} % µmax`, num: true, html: (x) => fmt(x.g20) },
        { key: "gmax", label: "At µmax", num: true, html: (x) => fmt(x.gmax) });
    }
    const t = table(document.getElementById("ptbl"), { columns, rows, sort: "name", dir: "asc", empty: "No product can be secreted in this medium." });
    const count = () => { document.getElementById("pcount").textContent = `${t.shown().length} products`; };
    count();
    document.getElementById("pq").addEventListener("input", (e) => {
      const q = e.target.value.trim().toLowerCase();
      t.update(rows.filter((x) => !q || x.name.toLowerCase().includes(q) || x.c.includes(q) || x.formula.toLowerCase().includes(q)));
      count();
    });
    document.getElementById("pcsv").addEventListener("click", () =>
      downloadCsv(`${d.id}_${med.id}_products.csv`, ["compound", "name", "formula", "max_nogrowth", "max_growth20", "max_growthmax"],
        t.shown().map((x) => [x.c, x.name, x.formula, x.ng, x.g20, x.gmax])));
  }

  // ------------------------------------------------------------------ view: media
  function viewMedia() {
    const m = state.m, med = mediumById(m), base = media().find((x) => x.base === med.base && x.light && x.oxic);
    const missing = base.compounds.filter((c) => !med.compounds.some((d) => d[0] === c[0])).map((c) => cname(c[0]));
    app.innerHTML = `
      <div class="page-head"><h2>Ocean media</h2><p>Two base media, each with and without light (photons) and O₂</p></div>
      <div class="cards">${media().map((x) => `
        <div class="card${x.id === m ? " active" : ""}" data-m="${x.id}">
          <h4>${esc(x.label)}</h4>
          <div class="row"><span>Compounds</span><b>${x.compounds.length}</b></div>
          <div class="row"><span>MAGs that grow</span><b>${x.n_grow.toLocaleString("en-US")} of ${nModels().toLocaleString("en-US")}</b></div>
          <div class="row"><span>Median µmax (those that grow)</span><b>${fmt(x.median_mu)} h⁻¹</b></div>
        </div>`).join("")}</div>
      <div class="panel">
        <h3>${esc(med.label)}</h3>
        <p class="note">${med.compounds.length} compounds, each taken up at most at the listed rate (mmol gDW⁻¹ h⁻¹), and the uptake budgets limit the total C, N, P and S taken up.
        ${missing.length ? "Removed from the base medium: <b>" + missing.map(esc).join(", ") + "</b>." : ""}
        ${med.base === "complete" ? "Results in this medium use the reconstructions gap-filled on the complete ocean medium (<code>ocean_complete_media.csv</code>, folder <code>curated_final/complete_medium</code>)." : "LS2N is a minimal marine medium (<code>ocean_ComBi_LS2N_media.csv</code>). Results in this medium use the reconstructions gap-filled on it (folder <code>curated_final/LS2N_medium</code>): the reconstructions gap-filled on the complete medium need amino acids and vitamins that LS2N lacks."}</p>
        <div class="controls"><input type="search" id="mq" placeholder="Filter compounds"><button id="mcsv">Download CSV</button><span class="count" id="mcount"></span></div>
        <div id="mtbl"></div>
        <p class="hint">Number of MAGs, of the ${med.n_grow} that grow here, for which the compound is essential (no growth without it), is in every minimal medium, or is in at least one minimal medium.</p>
      </div>`;
    app.querySelectorAll(".card").forEach((c) => c.addEventListener("click", () => setMedium(c.dataset.m)));
    const rows = med.compounds.map(([c, b, ne, nall, nany]) => ({ c, name: cname(c), formula: cformula(c), b, ne, nall, nany }));
    const t = table(document.getElementById("mtbl"), {
      columns: [
        { key: "name", label: "Compound", html: (x) => esc(x.name) },
        { key: "c", label: "ID", html: (x) => seed(x.c) },
        { key: "formula", label: "Formula", html: (x) => `<span class="mono">${esc(x.formula)}</span>` },
        { key: "b", label: "Max uptake", num: true },
        { key: "ne", label: "Essential for", num: true, title: "MAGs that cannot grow without it" },
        { key: "nall", label: "In every minimal medium of", num: true, title: "MAGs with the compound in all their minimal media" },
        { key: "nany", label: "In some minimal medium of", num: true, title: "MAGs with the compound in at least one minimal medium" },
      ],
      rows, sort: "ne", dir: "desc",
    });
    const count = () => { document.getElementById("mcount").textContent = `${t.shown().length} compounds`; };
    count();
    document.getElementById("mq").addEventListener("input", (e) => {
      const q = e.target.value.trim().toLowerCase();
      t.update(rows.filter((x) => !q || x.name.toLowerCase().includes(q) || x.c.includes(q) || x.formula.toLowerCase().includes(q)));
      count();
    });
    document.getElementById("mcsv").addEventListener("click", () =>
      downloadCsv(`medium_${med.id}.csv`, ["compound", "name", "formula", "max_uptake", "essential_for_mags", "in_every_minimal_medium_of_mags", "in_some_minimal_medium_of_mags"],
        t.shown().map((x) => [x.c, x.name, x.formula, x.b, x.ne, x.nall, x.nany])));
  }

  // ------------------------------------------------------------------ view: products
  function viewProducts() {
    const m = state.m, med = mediumById(m), S = store.catalog.settings;
    const rows = Object.entries(store.catalog.products).filter(([, v]) => v[m]).map(([c, v]) => ({
      c, name: cname(c), formula: cformula(c), ng: v[m][0], g20: v[m][1], gmax: v[m][2],
    }));
    app.innerHTML = `
      <div class="page-head"><h2>Products</h2><p>Compounds that at least one MAG can secrete alone in the <b>${esc(med.label)}</b></p></div>
      <div class="panel">
        <div class="controls"><input type="search" id="q" placeholder="Filter products (name, ID or formula)"><button id="csv">Download CSV</button><span class="count" id="count"></span></div>
        <div id="tbl"></div>
        <p class="hint">Number of MAGs (of ${nModels().toLocaleString("en-US")}) that can secrete each product with no growth requirement, while growing at ≥ ${S.floor_fraction * 100} % of µmax, and at µmax. Click a product for the MAGs that make it.</p>
      </div>`;
    const t = table(document.getElementById("tbl"), {
      columns: [
        { key: "name", label: "Product", html: (x) => productLink(x.c) },
        { key: "c", label: "ID", html: (x) => seed(x.c) },
        { key: "formula", label: "Formula", html: (x) => `<span class="mono">${esc(x.formula)}</span>` },
        { key: "ng", label: "MAGs · no growth", num: true },
        { key: "g20", label: `MAGs · ≥${S.floor_fraction * 100} % µmax`, num: true },
        { key: "gmax", label: "MAGs · at µmax", num: true },
      ],
      rows, sort: "ng", dir: "desc", rowHref: (x) => href("product", x.c),
    });
    const count = () => { document.getElementById("count").textContent = `${t.shown().length} products`; };
    count();
    document.getElementById("q").addEventListener("input", (e) => {
      const q = e.target.value.trim().toLowerCase();
      t.update(rows.filter((x) => !q || x.name.toLowerCase().includes(q) || x.c.includes(q) || x.formula.toLowerCase().includes(q)));
      count();
    });
    document.getElementById("csv").addEventListener("click", () =>
      downloadCsv(`products_${m}.csv`, ["compound", "name", "formula", "mags_nogrowth", "mags_growth20", "mags_growthmax"],
        t.shown().map((x) => [x.c, x.name, x.formula, x.ng, x.g20, x.gmax])));
  }

  function viewProduct() {
    const c = state.id, m = state.m, med = mediumById(m), S = store.catalog.settings;
    const entry = store.catalog.products[c] || {};
    app.innerHTML = `
      <div class="crumbs"><a href="${href("products")}">Products</a> / ${esc(cname(c))}</div>
      <div class="page-head"><h2>${esc(cname(c))}</h2><span>${seed(c)}</span><span class="mono note">${esc(cformula(c))}</span></div>
      <div class="panel"><h3>MAGs that can secrete it, by medium</h3>${mediumPills(m)}<div id="bymed"></div></div>
      <div class="panel"><h3>Producers in the ${esc(med.short)} medium</h3><div id="prodtbl" class="loading">Loading…</div></div>`;
    bindPills(app);
    const counts = (x) => entry[x.id] || [0, 0, 0];
    table(document.getElementById("bymed"), {
      columns: [
        { key: "order", label: "Medium", html: (x) => (x.id === m ? `<b>${esc(x.label)}</b>` : esc(x.label)) },
        { key: "ng", label: "No growth", num: true },
        { key: "g20", label: `≥${S.floor_fraction * 100} % µmax`, num: true },
        { key: "gmax", label: "At µmax", num: true },
      ],
      rows: media().map((x, i) => ({ id: x.id, label: x.label, order: i, ng: counts(x)[0], g20: counts(x)[1], gmax: counts(x)[2] })),
      sort: "order", dir: "asc", rowHref: (x) => href("product", c, x.id),
    });
    loadProducts(m).then((p) => {
      if (state.view !== "product" || state.id !== c || state.m !== m) return;
      const list = (p.producers[c] || []).map(([i, ng, g20, gmax]) => {
        const r = store.catalog.models[i];
        return { id: r[0], domain: r[1], mu: r[F + NF * mediumIndex(m)], ng, g20, gmax };
      });
      const box = document.getElementById("prodtbl");
      box.className = "";
      box.innerHTML = `<div class="controls"><input type="search" id="q" placeholder="Search MAG ID"><button id="csv">Download CSV</button><span class="count" id="count"></span></div><div id="ptbl"></div>
        <p class="hint">Maximum secretion rate (mmol gDW⁻¹ h⁻¹) of ${esc(cname(c))} by each MAG alone.</p>`;
      const t = table(document.getElementById("ptbl"), {
        columns: [
          { key: "id", label: "MAG", html: (x) => modelLink(x.id) },
          { key: "domain", label: "Domain" },
          { key: "mu", label: "µmax (h⁻¹)", num: true, html: (x) => fmt(x.mu) },
          { key: "ng", label: "No growth", num: true, html: (x) => fmt(x.ng) },
          { key: "g20", label: `≥${S.floor_fraction * 100} % µmax`, num: true, html: (x) => fmt(x.g20) },
          { key: "gmax", label: "At µmax", num: true, html: (x) => fmt(x.gmax) },
        ],
        rows: list, sort: "ng", dir: "desc", rowHref: (x) => href("model", x.id), empty: "No MAG can secrete it in this medium.",
      });
      const count = () => { document.getElementById("count").textContent = `${t.shown().length} MAGs`; };
      count();
      document.getElementById("q").addEventListener("input", (e) => {
        const q = e.target.value.trim().toLowerCase();
        t.update(list.filter((x) => !q || x.id.toLowerCase().includes(q)));
        count();
      });
      document.getElementById("csv").addEventListener("click", () =>
        downloadCsv(`${c}_${m}_producers.csv`, ["mag", "domain", "mu_max_per_h", "max_nogrowth", "max_growth20", "max_growthmax"],
          t.shown().map((x) => [x.id, x.domain, x.mu, x.ng, x.g20, x.gmax])));
    }).catch((e) => { document.getElementById("prodtbl").textContent = e.message; });
  }

  // ------------------------------------------------------------------ view: methods
  function viewMethods() {
    const c = store.catalog, S = c.settings, b = S.budgets;
    app.innerHTML = `<div class="panel prose">
      <h2>Methods</h2>
      <h3>Models</h3>
      <p>The curated gapseq models of the ${nModels().toLocaleString("en-US")} MAGs in <code>Models/gapseq/models/curated_final</code> of
      <code>mathomics/tara_chile_metabolic_models</code>${c.models_commit ? " (commit <code>" + esc(c.models_commit.slice(0, 8)) + "</code>)" : ""}. Every MAG has two reconstructions:
      one gap-filled on the complete ocean medium (<code>complete_medium/</code>, used for the four complete media and by the phenotypeCom community runs) and one gap-filled
      on the LS2N medium (<code>LS2N_medium/</code>, used for the four LS2N media). The reconstructions gap-filled on the complete medium cannot grow in LS2N: they need amino acids
      and vitamins that it lacks. The objective of every model is its biomass reaction.</p>
      <h3>Media</h3>
      <p>Two base media from <code>Models/gapseq/media</code>: the complete ocean medium (<code>ocean_complete_media.csv</code>, 125 compounds) and the LS2N minimal marine medium
      (<code>ocean_ComBi_LS2N_media.csv</code>, 34 compounds). Each base comes in four variants: with light and O₂, in the dark (no photons, <code>cpd11632</code>),
      without O₂ (<code>cpd00007</code>), and both. They match the dark and anoxic medium files of the same folder. Every medium compound can be taken up at most at 100 mmol gDW⁻¹ h⁻¹.</p>
      <h3>The problem of one MAG</h3>
      <p>Each MAG is modelled alone, as in the single-member growth and product QC of phenotypeCom: flux balance <i>S v = 0</i>; exchanges (single-metabolite reactions whose ID starts with <code>EX_</code>;
      the drain of the biomass metabolite stays inside the model) take up medium compounds at most at their bound, other compounds can only be secreted, and every exchange can secrete up to ${S.bound_inf};
      other reactions keep their bounds from the SBML file. The gross uptake of atoms is limited by budgets (mmol atom gDW⁻¹ h⁻¹):
      C ${b.C.toFixed(3)}, N ${b.N}, P ${b.P}, S ${b.S}: for every exchanged compound with C, N, P or S, an auxiliary variable <i>w ≥</i> uptake, and
      <i>Σ a<sub>e</sub> w ≤ b<sub>e</sub></i> for each element <i>e</i>. All problems were solved with HiGHS.</p>
      <h3>Maximum specific growth rate</h3>
      <p>µmax is the maximum flux of the biomass reaction (h⁻¹) with the budgets. A MAG grows in a medium when µmax &gt; ${S.growth_tol}. The rate without budgets (uptake limited only by the 100 per compound) is given for comparison; it is the one of the model curation report.</p>
      <h3>Minimal requirements</h3>
      <ul>
        <li><b>Essential compounds:</b> each compound taken up in the optimal solution at µmax is removed from the medium in turn and µmax is solved again; the compound is essential when the MAG then cannot grow. Compounds not taken up at that solution cannot be essential. The fraction of µmax left without each compound is shown as “growth without it”.</li>
        <li><b>Minimal media:</b> the smallest sets of medium compounds with which the MAG still grows at ≥ ${S.floor_fraction * 100} % of its µmax in that medium (the growth floor of the community runs), as a MILP with one binary per medium compound: uptake ≤ <i>M</i> × binary, where <i>M</i> is the largest uptake of the compound at that growth floor, so that the integrality tolerance cannot leak usable traces of a vitamin or a metal. All minimal media of that size are then enumerated, as in EMAF: the size is fixed, each medium found is excluded with a no-good cut, and the search goes on until no other medium of that size exists (at most ${S.min_media_cap} media and ${S.min_media_time / 60} CPU minutes per MAG and medium; each MILP has a ${S.mip_time_limit} s limit). The essential compounds are in every minimal medium, so their binaries are fixed to 1. Each minimal medium is checked with an LP (growth with only its compounds).</li>
      </ul>
      <h3>Producible products</h3>
      <p>Candidate products are the exchanged compounds with C, N, P or S, compounds without a formula, and O₂ (photons excluded), as in phenotypeCom's product classification. For each candidate, its secretion is maximized in three conditions:
      no growth requirement (µ ≥ 0), µ ≥ ${S.floor_fraction * 100} % of µmax, and µ ≥ µmax (1 − 10⁻⁹) (a relative slack, so that slow growers cannot trade a visible share of their growth for products). A product is producible when its maximum exceeds ${S.prod_tol} mmol gDW⁻¹ h⁻¹.
      With no growth requirement and no maintenance cost, “producible” means that the MAG has a route from the medium to the compound; the growth columns show what it can secrete while growing.</p>
      <h3>Samples</h3>
      <p>“Samples” is the number of the ${c.n_samples} Tara Chile samples in which the MAG is present (the membership used by the phenotypeCom community runs).</p>
      <h3>Data and code</h3>
      <p>The pipeline is in <code>pipeline/</code> of this repository and the result tables in <code>results/</code> (growth rates, essential compounds, minimal media, growth without each compound, products and media). Results generated ${esc(c.generated)}.</p>
    </div>`;
  }
})();
