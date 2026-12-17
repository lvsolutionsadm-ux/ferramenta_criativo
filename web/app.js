{
// ---------- utilidades ----------
const $ = (i) => document.getElementById(i);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const norm = (t) => t.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "");
const brl = (n) => n == null || n === "" ? "" : Number(n).toLocaleString("pt-BR", { style: "currency", currency: "BRL" });
const store = {
  get(k, d) { try { const v = localStorage.getItem("criativo." + k); return v == null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem("criativo." + k, JSON.stringify(v)); } catch {} },
};
const ACTIVE = ["queued", "running"];
const STATUS = { queued: "na fila", running: "rodando", succeeded: "pronto", failed: "erro", cancelled: "cancelado" };
const LAYOUT = { legenda: "Título + legenda", oferta: "Título + oferta", null: "Selos + legenda" };

let LIVE = false;
const S = { products: [], projects: [], voices: [], assets: [], jobs: [], creatives: [],
  productId: store.get("product", null), projectId: store.get("project", null), galFilter: "all",
  lote: { n: 4, slots: [], mode: "moderado", edit: "natural", voices: [], strat: "alternar", price: true } };

function toast(t) { const el = $("toast"); el.textContent = t; el.hidden = false; clearTimeout(toast.t); toast.t = setTimeout(() => (el.hidden = true), 3200); }
function setMsg(id, t, kind = "") { const el = $(id); el.textContent = t; el.className = "msg " + kind; }

// ---------- API ----------
async function api(method, path, body) {
  if (!LIVE) return Demo.req(method, path, body);
  const opt = { method, headers: {} };
  if (body instanceof FormData) opt.body = body;
  else if (body !== undefined) { opt.body = JSON.stringify(body); opt.headers["Content-Type"] = "application/json"; }
  const r = await fetch(path, opt);
  const data = await r.json().catch(() => null);
  if (!r.ok) {
    let d = data?.detail ?? r.statusText;
    if (Array.isArray(d)) d = d.map((x) => `${(x.loc || []).slice(1).join(".")}: ${x.msg}`).join("; ");
    const e = new Error(d); e.status = r.status; throw e;
  }
  return data;
}
async function detect() {
  try {
    const ctl = new AbortController(); const t = setTimeout(() => ctl.abort(), 2500);
    const r = await fetch("/health", { signal: ctl.signal }); clearTimeout(t);
    const j = await r.json(); return j && j.app === "criativo";
  } catch { return false; }
}

// ---------- carregamento ----------
const product = () => S.products.find((p) => p.id === S.productId);
const project = () => S.projects.find((p) => p.id === S.projectId);
const voiceName = (id) => S.voices.find((v) => v.id === id)?.name || "voz removida";

async function loadProducts() {
  S.products = await api("GET", "/products");
  if (!product()) S.productId = S.products[0]?.id || null;
  store.set("product", S.productId);
}
async function loadProjects() {
  S.projects = S.productId ? await api("GET", "/projects?product_id=" + S.productId) : [];
  if (!project()) S.projectId = S.projects[0]?.id || null;
  store.set("project", S.projectId);
}
async function loadAssets() { S.assets = S.productId ? await api("GET", "/assets?product_id=" + S.productId) : []; }
async function loadVoices() { S.voices = await api("GET", "/voices"); }
async function loadCreatives() { S.creatives = S.projectId ? await api("GET", "/creatives?project_id=" + S.projectId) : []; }
async function loadJobs() { S.jobs = await api("GET", "/jobs?limit=30"); }

async function reloadAll() {
  await Promise.all([loadProducts(), loadVoices()]);
  await Promise.all([loadProjects(), loadAssets()]);
  await Promise.all([loadCreatives(), loadJobs()]);
  loteFromProject();
  renderAll();
}

// ---------- navegação ----------
const VIEWS = ["painel", "produto", "lote", "vozes", "galeria"];
function route() {
  const v = VIEWS.includes(location.hash.slice(1)) ? location.hash.slice(1) : "painel";
  VIEWS.forEach((x) => ($("v-" + x).hidden = x !== v));
  document.querySelectorAll(".tabs a").forEach((a) => a.classList.toggle("on", a.dataset.view === v));
  if (v === "painel") $("termInput").focus({ preventScroll: true });
}
addEventListener("hashchange", route);

// ---------- render ----------
function renderAll() { renderCtx(); renderProduct(); renderAssets(); renderLote(); renderVoices(); renderJobs(); renderGallery(); }

function renderCtx() {
  const p = product(), pr = project(), o = p?.offer;
  $("eyebrow").textContent = [p?.name, pr?.name].filter(Boolean).join("  ·  ") || "Comece cadastrando um produto";
  renderStats();
  const opts = (list, sel) => list.map((x) => `<option value="${esc(x.id)}"${x.id === sel ? " selected" : ""}>${esc(x.name)}</option>`).join("");
  $("prodSel").innerHTML = S.products.length ? opts(S.products, S.productId) : `<option value="">Nenhum produto ainda</option>`;
  $("projSel").innerHTML = S.projects.length ? opts(S.projects, S.projectId) : `<option value="">Nenhum projeto ainda</option>`;
  $("galSel").innerHTML = $("projSel").innerHTML;
}
function renderStats() {
  const o = product()?.offer;
  const ready = S.creatives.filter((c) => c.video_url).length;
  const act = S.jobs.filter((j) => ACTIVE.includes(j.status)).length;
  const tiles = [
    ["Vídeos prontos", ready, `de ${S.creatives.length} no projeto`, "#galeria"],
    ["Em andamento", act, act ? "acompanhe ao lado" : "nada na fila", "#painel"],
    ["Vozes ativas", S.voices.length, `${S.lote.voices.length} no lote`, "#vozes"],
    ["Oferta", o && (o.promo_price || o.discount_pct || o.free_shipping) ? (o.show_price && o.promo_price ? brl(o.promo_price) : o.discount_pct ? o.discount_pct + "% off" : "Frete grátis") : "—",
      o ? [o.discount_pct && o.show_price && o.promo_price ? o.discount_pct + "% off" : "", o.free_shipping ? "frete grátis" : ""].filter(Boolean).join(" · ") || "cadastrada" : "sem oferta", "#produto"],
  ];
  $("ctx").innerHTML = tiles.map(([l, v, sub, h], i) => `<a class="stat${i === 1 && act ? " hot" : ""}" href="${h}"><span>${esc(l)}</span><b>${esc(v)}</b><small>${esc(sub)}</small></a>`).join("");
}
function offerLine(o) {
  const bits = [];
  if (o.show_price && o.promo_price) bits.push(brl(o.promo_price));
  if (o.discount_pct) bits.push(`${o.discount_pct}% off`);
  if (o.free_shipping) bits.push("frete grátis");
  return bits.join(" · ") || "cadastrada";
}

// produto e oferta
let facts = [];
function renderProduct() {
  const p = product() || {};
  $("pName").value = p.name || ""; $("pCat").value = p.category || ""; $("pAud").value = p.target_audience || ""; $("pDesc").value = p.description || "";
  facts = (p.facts || []).map((f) => ({ ...f })); if (!facts.length) facts.push({ text: "", source: "" });
  renderFacts();
  const o = p.offer || {};
  $("oShow").checked = !!o.show_price; $("oOrig").value = o.original_price ?? ""; $("oPromo").value = o.promo_price ?? "";
  $("oDisc").value = o.discount_pct ?? ""; $("oShip").checked = !!o.free_shipping; $("oCond").value = o.conditions || "";
  $("oStock").checked = !!o.limited_stock; $("oEvid").value = o.limited_stock_evidence || ""; $("oUntil").value = (o.valid_until || "").slice(0, 10);
  offerPreview();
}
function renderFacts() {
  $("factList").innerHTML = facts.map((f, i) => `<div class="factrow">
    <input data-i="${i}" data-k="text" value="${esc(f.text)}" placeholder="ex.: Dobrável, encosta na parede" aria-label="Fato ${i + 1}">
    <input data-i="${i}" data-k="source" value="${esc(f.source)}" placeholder="fonte (ficha, vídeo…)" aria-label="Fonte do fato ${i + 1}">
    <button type="button" class="ghost sm danger" data-del="${i}" aria-label="Remover fato ${i + 1}">Remover</button></div>`).join("");
}
$("factList").addEventListener("input", (e) => { const d = e.target.dataset; if (d.i) facts[+d.i][d.k] = e.target.value; });
$("factList").addEventListener("click", (e) => { const i = e.target.dataset.del; if (i != null) { facts.splice(+i, 1); renderFacts(); } });
$("factAdd").onclick = () => { facts.push({ text: "", source: "" }); renderFacts(); $("factList").lastElementChild.querySelector("input").focus(); };

function offerBody() {
  const num = (id) => ($(id).value === "" ? null : Number($(id).value));
  return { show_price: $("oShow").checked, original_price: num("oOrig"), promo_price: num("oPromo"), discount_pct: num("oDisc"),
    free_shipping: $("oShip").checked, conditions: $("oCond").value.trim(), limited_stock: $("oStock").checked,
    limited_stock_evidence: $("oEvid").value.trim(), valid_until: $("oUntil").value ? $("oUntil").value + "T23:59:59" : null };
}
function offerPreview() {
  const o = offerBody();
  $("oEvidWrap").hidden = !o.limited_stock;
  const parts = [];
  if (o.show_price && o.original_price && o.promo_price) parts.push(`<s>${brl(o.original_price)}</s> ${brl(o.promo_price)}`);
  else if (o.show_price && o.promo_price) parts.push(brl(o.promo_price));
  if (o.discount_pct) parts.push(`<em>${esc(o.discount_pct)}% OFF</em>`);
  if (o.free_shipping) parts.push("Frete grátis");
  if (o.conditions) parts.push(esc(o.conditions));
  $("offerPrev").innerHTML = parts.length ? parts.join(" ") + `<small>Como o selo de oferta aparece no vídeo</small>` : `<small>Sem oferta: os vídeos usam “Condição exclusiva no Saiba Mais”.</small>`;
}
$("offerForm").addEventListener("input", offerPreview);

$("prodSel").onchange = async (e) => { S.productId = e.target.value; store.set("product", S.productId); S.projectId = null; await reloadAll(); };
$("prodNew").onclick = () => { S.productId = null; renderProduct(); renderAssets(); $("pName").focus(); setMsg("prodMsg", "Preencha e salve para criar o produto."); };
$("prodForm").onsubmit = async (e) => {
  e.preventDefault();
  const body = { name: $("pName").value.trim(), category: $("pCat").value.trim(), target_audience: $("pAud").value.trim(),
    description: $("pDesc").value.trim(), facts: facts.filter((f) => f.text.trim()).map((f) => ({ text: f.text.trim(), source: f.source.trim() })) };
  try {
    const p = S.productId ? await api("PATCH", "/products/" + S.productId, body) : await api("POST", "/products", body);
    S.productId = p.id; store.set("product", p.id);
    await reloadAll(); setMsg("prodMsg", "Produto salvo.", "ok");
  } catch (er) { setMsg("prodMsg", er.message, "err"); }
};
$("offerForm").onsubmit = async (e) => {
  e.preventDefault();
  if (!S.productId) return setMsg("offerMsg", "Salve o produto primeiro.", "err");
  const o = offerBody();
  if (o.limited_stock && !o.limited_stock_evidence) return setMsg("offerMsg", "Estoque limitado precisa de prova.", "err");
  try { await api("PUT", `/products/${S.productId}/offer`, o); await loadProducts(); renderCtx(); setMsg("offerMsg", "Oferta salva. A anterior fica no histórico.", "ok"); }
  catch (er) { setMsg("offerMsg", er.message, "err"); }
};

const ORIGIN = { supplier: "Fornecedor", user_upload: "Gravado por mim", own_production: "Produção própria", licensed_stock: "Banco com licença", reference_only: "Só referência" };
const AUTH = { authorized: "autorizado", pending: "pendente", rejected: "recusado", reference_only: "só referência" };
function renderAssets() {
  $("assetList").innerHTML = S.assets.length ? S.assets.map((a) => `<div class="asset"><b>${esc(a.filename)}</b>
    <span class="muted">${esc(ORIGIN[a.origin] || a.origin)}${a.duration ? " · " + Math.round(a.duration) + " s" : ""}</span>
    <div class="row" style="margin-top:6px"><span class="tag ${a.authorization_status === "authorized" ? "succeeded" : ""}">${esc(AUTH[a.authorization_status] || a.authorization_status)}</span>
    ${a.authorized_by ? `<span class="muted small">por ${esc(a.authorized_by)}</span>` : ""}</div></div>`).join("")
    : `<div class="empty">Nenhum vídeo deste produto ainda.</div>`;
}
$("assetForm").onsubmit = async (e) => {
  e.preventDefault();
  if (!S.productId) return toast("Salve o produto primeiro.");
  const f = new FormData();
  f.append("file", $("aFile").files[0]); f.append("origin", $("aOrigin").value); f.append("product_id", S.productId);
  f.append("authorized_by", $("aBy").value.trim()); f.append("authorization_note", $("aNote").value.trim());
  try { await api("POST", "/assets/upload", f); e.target.reset(); await loadAssets(); renderAssets(); toast("Vídeo enviado."); }
  catch (er) { toast(er.message); }
};

// lote
function fromLayout(l) { return l === "oferta" ? { leg: false, off: true } : l === "legenda" ? { leg: true, off: false } : { leg: true, off: true }; }
function toLayout(s) { return !s.leg ? "oferta" : s.off ? null : "legenda"; }
function loteFromProject() {
  const st = project()?.settings || {}, L = S.lote;
  L.mode = st.copy_mode || "moderado"; L.edit = st.edit_style || "natural"; L.strat = st.voice_strategy || "alternar";
  L.voices = (st.voice_ids || (st.voice_id ? [st.voice_id] : [])).filter((id) => S.voices.some((v) => v.id === id));
  L.price = st.show_price !== false;
  const saved = st.layouts_padrao;
  L.slots = (Array.isArray(saved) && saved.length ? saved : ["legenda", "legenda", "oferta", "oferta"]).map(fromLayout);
  L.n = L.slots.length;
}
function setSeg(id, v) { document.querySelectorAll(`#${id} button`).forEach((b) => { b.classList.toggle("on", b.dataset.v === v); b.setAttribute("aria-checked", b.dataset.v === v); b.setAttribute("role", "radio"); }); }
function renderLote() {
  const L = S.lote;
  setSeg("segMode", L.mode); setSeg("segEdit", L.edit); setSeg("segStrat", L.strat);
  $("lShowPrice").checked = L.price; $("nVal").textContent = L.n;
  $("voicePick").innerHTML = S.voices.length ? S.voices.map((v) => `<button type="button" class="vchip${L.voices.includes(v.id) ? " on" : ""}" data-v="${esc(v.id)}" aria-pressed="${L.voices.includes(v.id)}">
    <span class="av">${esc(v.name.slice(0, 1).toUpperCase())}</span>${esc(v.name)}</button>`).join("") : `<span class="muted">Cadastre uma voz na aba Vozes.</span>`;
  const hook = ["Sem tempo pra academia?", "Cabe até no quarto", "Caminhe vendo o jogo", "Abre, treina e guarda"];
  $("slots").innerHTML = L.slots.slice(0, L.n).map((s, i) => {
    const l = toLayout(s);
    const vid = L.voices.length ? (L.strat === "sortear" ? "sorteada" : voiceName(L.voices[i % L.voices.length])) : "sem voz";
    return `<div class="slot"><h3>Vídeo ${i + 1}<span class="tag">${esc(vid)}</span></h3>
      <div class="phone" aria-hidden="true">${l === null ? `<span class="g">SEM TEMPO?</span>` : `<span class="t">${hook[i % 4]}</span>`}
        ${s.off && l === "oferta" ? `<span class="o">${esc(offerLine(product()?.offer || {}) === "cadastrada" ? "Oferta" : offerLine(product()?.offer || {}))}</span>` : ""}
        ${s.leg ? `<span class="s">Dobra e <i>guarda</i> em segundos</span>` : ""}</div>
      <div class="tg">Legenda<div class="seg"><button type="button" data-i="${i}" data-k="leg" data-v="1" class="${s.leg ? "on" : ""}">Sim</button><button type="button" data-i="${i}" data-k="leg" data-v="0" class="${!s.leg ? "on" : ""}">Não</button></div></div>
      <div class="tg">Oferta<div class="seg"><button type="button" data-i="${i}" data-k="off" data-v="1" class="${s.off ? "on" : ""}">Sim</button><button type="button" data-i="${i}" data-k="off" data-v="0" class="${!s.off ? "on" : ""}">Não</button></div></div>
      <span class="fmt">${LAYOUT[l]}</span></div>`;
  }).join("");
  if ($("ctx").childElementCount) renderStats();
}
$("slots").addEventListener("click", (e) => {
  const d = e.target.dataset; if (d.i == null) return;
  const s = S.lote.slots[+d.i]; s[d.k] = d.v === "1";
  if (!s.leg && !s.off) d.k === "leg" ? (s.off = true) : (s.leg = true);
  renderLote();
});
$("voicePick").addEventListener("click", (e) => {
  const b = e.target.closest("[data-v]"); if (!b) return;
  const L = S.lote, id = b.dataset.v; L.voices = L.voices.includes(id) ? L.voices.filter((x) => x !== id) : [...L.voices, id]; renderLote();
});
for (const [seg, key] of [["segMode", "mode"], ["segEdit", "edit"], ["segStrat", "strat"]])
  $(seg).addEventListener("click", (e) => { const v = e.target.dataset.v; if (v) { S.lote[key] = v; renderLote(); } });
$("lShowPrice").onchange = (e) => (S.lote.price = e.target.checked);
function setN(n) { const L = S.lote; L.n = Math.max(1, Math.min(10, n)); while (L.slots.length < L.n) L.slots.push({ leg: true, off: false }); renderLote(); }
$("nMinus").onclick = () => setN(S.lote.n - 1);
$("nPlus").onclick = () => setN(S.lote.n + 1);
document.querySelector(".quick").addEventListener("click", (e) => {
  const q = e.target.dataset.q; if (!q) return; const L = S.lote;
  L.slots = [...Array(L.n)].map((_, i) => fromLayout(q === "meio" ? (i < Math.ceil(L.n / 2) ? "legenda" : "oferta") : q)); renderLote();
});
$("projSel").onchange = async (e) => { S.projectId = e.target.value; store.set("project", S.projectId); await loadCreatives(); loteFromProject(); renderAll(); };
$("galSel").onchange = $("projSel").onchange;
$("projNew").onclick = () => newProject();

function newProject(cb) {
  if (!S.productId) return toast("Cadastre um produto primeiro.");
  const d = new Date().toLocaleDateString("pt-BR", { day: "2-digit", month: "2-digit" });
  modal("Novo projeto", `<label>Nome do projeto <input id="mProj" value="Lote ${d}"></label>`, async () => {
    const pr = await api("POST", "/projects", { product_id: S.productId, name: $("mProj").value.trim() || "Lote " + d, settings: {} });
    S.projectId = pr.id; store.set("project", pr.id); await loadProjects(); await loadCreatives(); loteFromProject(); renderAll(); cb && cb(pr);
  });
}

async function generate(layouts, opts = {}) {
  const L = S.lote;
  if (!S.productId) throw new Error("cadastre um produto primeiro");
  if (!S.projectId) {
    const d = new Date().toLocaleDateString("pt-BR", { day: "2-digit", month: "2-digit" });
    const pr = await api("POST", "/projects", { product_id: S.productId, name: "Lote " + d, settings: {} });
    S.projectId = pr.id; store.set("project", pr.id); await loadProjects();
  }
  const o = product()?.offer;
  if (layouts.includes("oferta") && !(o && ((o.show_price && o.promo_price) || o.discount_pct || o.free_shipping)))
    throw new Error("vídeo com oferta precisa de uma oferta cadastrada (preço visível, desconto ou frete grátis)");
  const mode = opts.mode || L.mode;
  await api("PATCH", `/projects/${S.projectId}/settings`, { copy_mode: mode, edit_style: opts.edit || L.edit, voice_ids: L.voices,
    voice_strategy: L.strat, show_price: L.price, layouts_padrao: layouts });
  const job = await api("POST", `/projects/${S.projectId}/generate`, { mode, layouts, produce: true });
  await loadProjects(); await loadJobs(); renderAll(); poll();
  return job;
}
$("genBtn").onclick = async () => {
  const layouts = S.lote.slots.slice(0, S.lote.n).map(toLayout);
  if (!S.lote.voices.length) return setMsg("genMsg", "Escolha pelo menos uma voz.", "err");
  setMsg("genMsg", "Enviando…");
  try { await generate(layouts); setMsg("genMsg", "Lote na fila. Acompanhe no Painel.", "ok"); log(`lote de ${layouts.length} vídeos enviado pela aba Vídeos do lote`, "ok"); }
  catch (er) { setMsg("genMsg", er.message, "err"); }
};

// vozes
function renderVoices() {
  $("voiceList").innerHTML = S.voices.length ? S.voices.map((v) => {
    const clone = v.provider === "chatterbox";
    return `<div class="voice"><span class="av${clone ? " clone" : ""}">${esc(v.name.slice(0, 1).toUpperCase())}</span>
      <div><b>${esc(v.name)}</b><p>${clone ? `Clonada por MP3 · autorizada por ${esc(v.consent_holder)}${v.consent_note ? " (" + esc(v.consent_note) + ")" : ""}` : `Voz pronta ${esc(v.provider)}${v.provider_voice_id ? " · " + esc(v.provider_voice_id) : ""}`}${v.gender ? " · " + esc(v.gender) : ""}</p></div>
      <button type="button" class="ghost sm danger" data-off="${esc(v.id)}">Desativar</button></div>`;
  }).join("") : `<div class="empty">Nenhuma voz cadastrada.</div>`;
}
$("voiceList").addEventListener("click", (e) => {
  const id = e.target.dataset.off; if (!id) return;
  modal("Desativar voz", `<p>A voz <b>${esc(voiceName(id))}</b> deixa de ser usada em vídeos novos. Os vídeos antigos continuam registrados.</p>`, async () => {
    await api("DELETE", "/voices/" + id); await loadVoices(); S.lote.voices = S.lote.voices.filter((x) => x !== id); renderVoices(); renderLote();
  });
});
const drop = $("drop");
["dragenter", "dragover"].forEach((t) => drop.addEventListener(t, () => drop.classList.add("over")));
["dragleave", "drop"].forEach((t) => drop.addEventListener(t, () => drop.classList.remove("over")));
$("vFile").onchange = () => {
  const f = $("vFile").files[0]; const a = $("vPrev");
  if (!f) { a.hidden = true; $("dropTxt").textContent = "Arraste o MP3 aqui ou clique para escolher"; return; }
  $("dropTxt").textContent = f.name; a.src = URL.createObjectURL(f); a.hidden = false;
  a.onloadedmetadata = () => { const d = a.duration; if (d && (d < 5 || d > 60)) toast(d < 5 ? "O áudio tem menos de 5 segundos de fala." : "Só os primeiros 20 segundos serão usados."); };
  if (!$("vName").value) $("vName").value = f.name.replace(/\.[^.]+$/, "");
};
$("voiceForm").onsubmit = async (e) => {
  e.preventDefault();
  const f = new FormData();
  f.append("name", $("vName").value.trim()); f.append("gender", $("vGender").value); f.append("reference_audio", $("vFile").files[0]);
  f.append("consent_holder", $("vHolder").value.trim()); f.append("consent_declared_by", $("vBy").value.trim()); f.append("consent_note", $("vNote").value.trim());
  if ($("vProof").files[0]) f.append("consent_proof", $("vProof").files[0]);
  setMsg("voiceMsg", "Enviando…");
  try { await api("POST", "/voices", f); e.target.reset(); $("vPrev").hidden = true; $("dropTxt").textContent = "Arraste o MP3 aqui ou clique para escolher"; await loadVoices(); renderVoices(); renderLote(); setMsg("voiceMsg", "Voz salva.", "ok"); }
  catch (er) { setMsg("voiceMsg", er.message, "err"); }
};
$("kAdd").onclick = async () => {
  const name = $("kName").value.trim(), vid = $("kId").value.trim(); if (!name || !vid) return toast("Informe nome e código da voz.");
  const f = new FormData(); f.append("name", name); f.append("provider", "kokoro"); f.append("provider_voice_id", vid);
  try { await api("POST", "/voices", f); $("kName").value = $("kId").value = ""; await loadVoices(); renderVoices(); renderLote(); toast("Voz pronta adicionada."); }
  catch (er) { toast(er.message); }
};

// tarefas
function jobTitle(j) {
  if (j.kind === "generate") return `Lote de ${(j.params?.layouts || []).length || j.params?.count || "?"} vídeos`;
  const c = S.creatives.find((x) => x.id === j.creative_id);
  return c ? `Vídeo ${c.slot}${c.version > 1 ? " v" + c.version : ""}` : "Vídeo";
}
function renderJobs() {
  const act = S.jobs.filter((j) => ACTIVE.includes(j.status)).length;
  $("jobsCount").textContent = act ? `${act} em andamento` : "nada rodando";
  $("jobs").innerHTML = S.jobs.length ? S.jobs.slice(0, 14).map((j) => `<div class="job ${esc(j.status)}">
    <div class="jobt"><b>${esc(jobTitle(j))}</b><div class="row"><span class="tag ${esc(j.status)}">${STATUS[j.status] || esc(j.status)}</span>
    ${ACTIVE.includes(j.status) ? `<button type="button" class="ghost sm danger" data-cancel="${esc(j.id)}">Cancelar</button>` : ""}</div></div>
    <div class="bar"><i style="width:${Math.round((j.progress || 0) * 100)}%"></i></div>
    <div class="step">${j.status === "failed" ? esc(j.error || "falhou") : esc(j.step || "")}${ACTIVE.includes(j.status) ? " · " + Math.round((j.progress || 0) * 100) + "%" : ""}</div></div>`).join("")
    : `<div class="empty">Nenhuma tarefa ainda. Gere um lote para começar.</div>`;
}
$("jobs").addEventListener("click", async (e) => { const id = e.target.dataset.cancel; if (id) await cancelJob(id); });
async function cancelJob(id) {
  try { await api("POST", `/jobs/${id}/cancel`); const j = S.jobs.find((x) => x.id === id); log(`cancelamento pedido: ${j ? jobTitle(j) : id}`, "sys"); await loadJobs(); renderJobs(); }
  catch (er) { toast(er.message); }
}

// galeria
function renderGallery() {
  const f = S.galFilter;
  setSeg("galFilter", f);
  const list = S.creatives.filter((c) => f === "all" || (c.settings?.layout ?? null) === f);
  $("gallery").innerHTML = list.length ? list.map((c) => {
    const j = S.jobs.find((x) => x.creative_id === c.id);
    const l = c.settings?.layout ?? null;
    const media = c.video_url ? `<video src="${esc(c.video_url)}" controls preload="metadata" playsinline></video>`
      : `<div class="ph"><div>${j && ACTIVE.includes(j.status) ? esc(j.step) + `<div class="bar"><i style="width:${Math.round(j.progress * 100)}%"></i></div>` : j ? esc(STATUS[j.status] || j.status) : "Roteiro pronto, vídeo ainda não produzido"}</div></div>`;
    return `<article class="vid"><div class="vw">${media}<span class="num">#${esc(c.slot)}</span></div><div class="meta"><b>Vídeo ${esc(c.slot)}${c.version > 1 ? " · versão " + esc(c.version) : ""}</b>
      <span class="muted">${esc(c.script?.title || c.angle)}</span>
      <div class="row"><span class="tag">${LAYOUT[l]}</span>${c.settings?.voice_id ? `<span class="tag">${esc(voiceName(c.settings.voice_id))}</span>` : ""}</div>
      ${c.video_url ? `<a href="${esc(c.video_url)}" download>Baixar MP4 ↓</a>` : ""}</div></article>`;
  }).join("") : `<div class="empty">Nenhum vídeo neste projeto ainda.</div>`;
}
$("galFilter").addEventListener("click", (e) => { const v = e.target.dataset.v; if (v) { S.galFilter = v; renderGallery(); } });

// acompanhamento
const seen = {};
let pollT;
async function poll() {
  clearTimeout(pollT);
  try {
    await loadJobs();
    let changed = false;
    for (const j of S.jobs) {
      const prev = seen[j.id];
      if (prev && prev !== j.status) {
        changed = true;
        if (j.status === "succeeded") log(`${jobTitle(j)}: pronto`, "ok");
        else if (j.status === "failed") log(`${jobTitle(j)}: erro: ${j.error}`, "err");
        else if (j.status === "cancelled") log(`${jobTitle(j)}: cancelado`, "dim");
      }
      if (!prev && j.kind === "produce") changed = true;
      seen[j.id] = j.status;
    }
    if (changed) await loadCreatives();
    renderJobs(); renderGallery(); renderStats();
    const act = S.jobs.filter((j) => ACTIVE.includes(j.status)).length;
    $("conn").textContent = (LIVE ? "Conectado" : "Demonstração") + (act ? ` · ${act} rodando` : "");
  } catch {}
  pollT = setTimeout(poll, S.jobs.some((j) => ACTIVE.includes(j.status)) ? 900 : 5000);
}

// modal
let modalOk;
function modal(title, html, ok) {
  $("mTitle").textContent = title; $("mBody").innerHTML = html; modalOk = ok; $("modal").hidden = false;
  ($("mBody").querySelector("input") || $("mOk")).focus();
}
$("mCancel").onclick = () => ($("modal").hidden = true);
$("mOk").onclick = async () => { try { await modalOk(); $("modal").hidden = true; } catch (er) { toast(er.message); } };
$("modal").addEventListener("keydown", (e) => { if (e.key === "Escape") $("modal").hidden = true; if (e.key === "Enter" && e.target.tagName === "INPUT") $("mOk").click(); });

// ---------- terminal ----------
function log(text, cls = "sys") {
  const p = document.createElement("p"); p.className = cls; p.textContent = text;
  const el = $("termLog"); el.append(p); el.scrollTop = el.scrollHeight;
}
const HELP = [
  "Comandos:",
  "  gerar 4 vídeos, 2 com legenda e 2 com oferta   lote com formato por vídeo",
  "  gerar 3 sem legenda modo agressivo              todos com título + oferta",
  "  status                                          tarefas em andamento",
  "  cancelar | cancelar tudo                        para a última tarefa ou todas",
  "  produto | produto esteira                       mostra ou troca o produto",
  "  vozes | usar vozes dora e alex                  lista ou escolhe as vozes do lote",
  "  galeria                                         abre os vídeos prontos",
  "  limpar                                          limpa o terminal",
];
const NUMS = { um: 1, uma: 1, dois: 2, duas: 2, tres: 3, quatro: 4, cinco: 5, seis: 6, sete: 7, oito: 8, nove: 9, dez: 10 };
function numify(t) { return t.replace(/\b(um|uma|dois|duas|tres|quatro|cinco|seis|sete|oito|nove|dez)\b/g, (w) => NUMS[w]); }
function parseGenerate(t) {
  const n1 = (re) => { const m = t.match(re); return m ? +m[1] : null; };
  let leg = n1(/(\d+)\s*(?:videos?\s*)?(?:com\s+)?legendas?/), off = n1(/(\d+)\s*(?:videos?\s*)?(?:com\s+)?(?:ofertas?|precos?)/);
  let total = n1(/(?:gerar|gera|criar|cria|fazer|faz|faca|produzir|produz)\s+(?:mais\s+)?(\d+)/) ?? n1(/(\d+)\s*videos?/);
  if (total == null) total = (leg || 0) + (off || 0) || S.lote.n;
  total = Math.max(1, Math.min(10, total));
  let layouts;
  if (/sem legenda/.test(t) && leg == null && off == null) layouts = Array(total).fill("oferta");
  else if (leg == null && off == null) layouts = Array(total).fill(/oferta|preco/.test(t) && !/legenda/.test(t) ? "oferta" : "legenda");
  else {
    if (leg == null) leg = Math.max(0, total - off); if (off == null) off = Math.max(0, total - leg);
    layouts = [...Array(leg).fill("legenda"), ...Array(off).fill("oferta")].slice(0, 10);
    while (layouts.length < total) layouts.push("legenda");
  }
  const mode = (t.match(/\b(white|moderado|agressivo)\b/) || [])[1];
  const edit = /dinamic/.test(t) ? "dinamico" : /natural/.test(t) ? "natural" : undefined;
  return { layouts, mode, edit };
}
async function runCommand(raw) {
  const t = numify(norm(raw.trim()));
  if (!t) return;
  log(raw, "you");
  try {
    if (/^(ajuda|help|\?|comandos)/.test(t)) return HELP.forEach((l) => log(l, "dim"));
    if (/^limpar|^clear/.test(t)) { $("termLog").innerHTML = ""; return; }
    if (/^cancel/.test(t)) {
      const act = S.jobs.filter((j) => ACTIVE.includes(j.status));
      if (!act.length) return log("nada rodando para cancelar", "dim");
      const targets = /tud|todas|todos/.test(t) ? act : [act.find((j) => j.kind === "generate") || act[0]];
      for (const j of targets) await cancelJob(j.id);
      return;
    }
    if (/^(status|tarefas?|progresso|andamento)/.test(t)) {
      await loadJobs(); const act = S.jobs.filter((j) => ACTIVE.includes(j.status));
      if (!act.length) return log("nada rodando agora", "dim");
      return act.forEach((j) => log(`${jobTitle(j)}: ${j.step || STATUS[j.status]} (${Math.round(j.progress * 100)}%)`));
    }
    if (/^(galeria|videos prontos|ver videos)/.test(t)) { location.hash = "galeria"; return log(`abrindo a galeria (${S.creatives.length} vídeos no projeto)`); }
    if (/^produtos?\b/.test(t)) {
      const q = t.replace(/^produtos?\s*/, "");
      if (q) { const p = S.products.find((x) => norm(x.name).includes(q)); if (!p) return log(`nenhum produto com “${q}”`, "err");
        S.productId = p.id; store.set("product", p.id); S.projectId = null; await reloadAll(); return log(`produto: ${p.name}`, "ok"); }
      const p = product(); if (!p) return log("nenhum produto cadastrado. Abra a aba Produto e oferta.", "err");
      log(`${p.name} · ${(p.facts || []).length} fatos · oferta: ${p.offer ? offerLine(p.offer) : "nenhuma"}`);
      return S.products.length > 1 && log("outros: " + S.products.filter((x) => x.id !== p.id).map((x) => x.name).join(", "), "dim");
    }
    if (/^usar vozes?|^vozes?\s+\w/.test(t) && !/^vozes?$/.test(t)) {
      const picked = S.voices.filter((v) => t.includes(norm(v.name).split(" ")[0]));
      if (!picked.length) return log("não achei essas vozes. Digite “vozes” para ver a lista.", "err");
      S.lote.voices = picked.map((v) => v.id); renderLote(); return log("vozes do lote: " + picked.map((v) => v.name).join(", "), "ok");
    }
    if (/^vozes?$/.test(t)) return S.voices.forEach((v) => log(`${S.lote.voices.includes(v.id) ? "● " : "○ "}${v.name} (${v.provider === "chatterbox" ? "clonada, autorizada por " + v.consent_holder : "pronta"})`));
    if (/gera|cria|faz|faca|produz/.test(t)) {
      const g = parseGenerate(t);
      if (!S.lote.voices.length && S.voices.length) S.lote.voices = [S.voices[0].id];
      if (g.mode) S.lote.mode = g.mode; if (g.edit) S.lote.edit = g.edit;
      S.lote.slots = g.layouts.map(fromLayout); S.lote.n = g.layouts.length; renderLote();
      const nl = g.layouts.filter((l) => l === "legenda").length, no = g.layouts.length - nl;
      log(`entendi: ${g.layouts.length} vídeos (${nl} com legenda, ${no} com oferta), tom ${S.lote.mode}, vozes ${S.lote.voices.map(voiceName).join(" e ") || "nenhuma"}`);
      await generate(g.layouts, g);
      return log("lote na fila. Acompanhe ao lado; digite “cancelar” para parar.", "ok");
    }
    log("não entendi. Digite “ajuda” para ver os comandos.", "err");
  } catch (er) { log("erro: " + er.message, "err"); }
}
let hist = store.get("hist", []), hi = hist.length;
$("termForm").onsubmit = (e) => { e.preventDefault(); const v = $("termInput").value; if (v.trim()) { hist = [...hist, v].slice(-50); store.set("hist", hist); hi = hist.length; } $("termInput").value = ""; runCommand(v); };
$("termInput").addEventListener("keydown", (e) => {
  if (e.key === "ArrowUp" && hi > 0) { $("termInput").value = hist[--hi]; e.preventDefault(); }
  if (e.key === "ArrowDown") { hi = Math.min(hist.length, hi + 1); $("termInput").value = hist[hi] || ""; e.preventDefault(); }
});
$("termClear").onclick = () => ($("termLog").innerHTML = "");
const CHIPS = ["gerar 4 vídeos, 2 com legenda e 2 com oferta", "gerar 3 sem legenda modo agressivo", "status", "cancelar", "vozes", "ajuda"];
$("termChips").innerHTML = CHIPS.map((c) => `<button type="button" data-c="${esc(c)}">${esc(c)}</button>`).join("");
$("termChips").addEventListener("click", (e) => { const c = e.target.dataset.c; if (c) runCommand(c); });

// ---------- início ----------
(async () => {
  route();
  LIVE = new URLSearchParams(location.search).has("demo") ? false : await detect();
  $("conn").textContent = LIVE ? "Conectado" : "Demonstração";
  $("conn").className = "pill " + (LIVE ? "live" : "demo");
  $("conn").title = LIVE ? "Ligado à API da ferramenta" : "Sem servidor: dados de exemplo";
  $("demoNote").hidden = LIVE;
  try { await reloadAll(); } catch (er) { log("não consegui carregar os dados: " + er.message, "err"); }
  S.jobs.forEach((j) => (seen[j.id] = j.status));
  log(LIVE ? "conectado à ferramenta. Digite “ajuda” para ver os comandos." : "modo demonstração: tudo aqui é exemplo e a geração é simulada. Digite “ajuda”.", "sys");
  poll();
})();
}
