/* AI Creative Studio — interface (HTML/CSS/JS puros, sem build). Conversa com a API em /api. */
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function api(path, opts = {}) {
  const o = { ...opts };
  if (o.json !== undefined) {
    o.body = JSON.stringify(o.json);
    o.headers = { "Content-Type": "application/json" };
    delete o.json;
  }
  const r = await fetch(path, o);
  const text = await r.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = text; }
  if (!r.ok) {
    let msg = data && data.detail ? data.detail : `erro ${r.status}`;
    if (Array.isArray(msg)) msg = msg.map((d) => d.msg).join("; ");
    throw new Error(msg);
  }
  return data;
}

function upload(url, form, onProgress) {
  return new Promise((resolve, reject) => {
    const x = new XMLHttpRequest();
    x.open("POST", url);
    x.upload.onprogress = (e) => e.lengthComputable && onProgress && onProgress(e.loaded / e.total);
    x.onload = () => {
      let d = null;
      try { d = JSON.parse(x.responseText); } catch { /* vazio */ }
      if (x.status >= 200 && x.status < 300) resolve(d);
      else reject(new Error((d && d.detail) || `erro ${x.status}`));
    };
    x.onerror = () => reject(new Error("falha de conexão com o servidor"));
    x.send(form);
  });
}

const fmtDur = (s) => {
  if (s == null) return "-";
  s = Math.round(s);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
};
const fmtSize = (b) => (b == null ? "-" : b > 1048576 ? `${(b / 1048576).toFixed(1).replace(".", ",")} MB` : `${Math.round(b / 1024)} KB`);
const fmtDate = (iso) => {
  if (!iso) return "";
  const d = new Date(iso.endsWith("Z") || iso.includes("+") ? iso : iso + "Z");
  return d.toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" });
};
const MODE_LABEL = { white: "White", moderado: "Moderada", agressivo: "Agressiva" };
const ROLE_LABEL = { hook: "gancho", development: "desenvolvimento", demo: "demonstração", benefit: "benefício", offer: "oferta", cta: "chamada" };

let toastTimer;
function toast(msg, bad = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "toast" + (bad ? " bad" : "");
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.hidden = true), bad ? 6000 : 3500);
}
function openModal(html) {
  $("#modalBody").innerHTML = html;
  $("#modal").hidden = false;
}
function closeModal() {
  $("#modal").hidden = true;
  $$("#modalBody video, #modalBody audio").forEach((m) => m.pause());
  $("#modalBody").innerHTML = "";
}
$("#modalX").onclick = closeModal;
$("#modal").addEventListener("click", (e) => e.target.id === "modal" && closeModal());
document.addEventListener("keydown", (e) => e.key === "Escape" && !$("#modal").hidden && closeModal());

async function pollJob(id, onUpdate) {
  for (;;) {
    let j;
    try { j = await api(`/api/jobs/${id}`); } catch (e) { await sleep(2500); continue; }
    onUpdate && onUpdate(j);
    if (["succeeded", "failed", "cancelled"].includes(j.status)) return j;
    await sleep(1200);
  }
}

/* ---------------- navegação ---------------- */
const loaders = {};
function route() {
  const v = (location.hash || "#painel").slice(1).split("?")[0];
  if (!$("#modal").hidden) closeModal();
  const name = ["painel", "criar", "analisar", "vozes", "galeria"].includes(v) ? v : "painel";
  $$(".view").forEach((el) => el.classList.toggle("on", el.id === `v-${name}`));
  $$(".nav a").forEach((a) => a.classList.toggle("on", a.dataset.view === name));
  loaders[name] && loaders[name]();
  window.scrollTo(0, 0);
}
window.addEventListener("hashchange", route);

/* ---------------- status da instalação ---------------- */
let statusCache = null;
async function loadStatus() {
  try { statusCache = await api("/api/status"); } catch { statusCache = null; }
  const el = $("#sideStatus");
  if (!statusCache) { el.innerHTML = `<span class="dot bad"></span>Servidor fora do ar`; return; }
  el.innerHTML = statusCache.ready ? `<span class="dot"></span>Tudo pronto` : `<span class="dot bad"></span><a href="#painel">Falta configurar</a>`;
  const box = $("#setup");
  const missing = statusCache.items.filter((i) => !i.ok);
  if (!missing.some((i) => i.required)) { box.hidden = true; return; }
  box.hidden = false;
  box.innerHTML = `<h3>O que falta configurar</h3><ul class="clean">${missing.map((i) =>
    `<li><b>${esc(i.name)}</b>${i.required ? "" : " (opcional)"}: ${esc(i.fix)}</li>`).join("")}</ul>`;
}

/* ---------------- PAINEL ---------------- */
function cardHtml(c) {
  return `<div class="card" data-creative="${c.id}">
    <div class="cover" style="background-image:url('${c.thumb_url || ""}')">${c.duration ? `<span class="dur">${fmtDur(c.duration)}</span>` : ""}</div>
    <div class="meta"><b>${esc(c.title || c.product || "Criativo")}</b><span>${esc(c.product)} · v${c.version} · ${fmtDate(c.created_at)}</span></div>
  </div>`;
}
loaders.painel = async () => {
  loadStatus();
  let d;
  try { d = await api("/api/dashboard"); } catch (e) { $("#stats").innerHTML = `<div class="empty">Não foi possível falar com o servidor: ${esc(e.message)}</div>`; return; }
  $("#stats").innerHTML = [
    ["Criativos produzidos", d.total], ["Em processamento", d.processing], ["Finalizados", d.finished], ["Análises realizadas", d.analyses],
  ].map(([l, v]) => `<div class="stat"><b>${v}</b><span>${l}</span></div>`).join("");
  $("#procBlock").hidden = !d.jobs.length;
  $("#procList").innerHTML = d.jobs.map((j) => `<div class="job" data-project="${j.project_id}">
      <div><b>${esc(j.name || "Novo criativo")}</b><div class="muted small">${esc(j.stages[(j.stage || 1) - 1] || "Na fila")} · ${esc(j.step)}</div></div>
      <span class="muted small">${Math.round(j.progress * 100)}%</span>
      <div class="bar"><i style="width:${Math.round(j.progress * 100)}%"></i></div></div>`).join("");
  $$("#procList .job").forEach((el) => (el.onclick = () => openProduction(el.dataset.project)));
  $("#recent").innerHTML = d.recent.length ? d.recent.map(cardHtml).join("") : `<div class="empty">Nenhum criativo ainda. <a class="link" href="#criar">Criar o primeiro</a></div>`;
  $$("#recent .card").forEach((el) => (el.onclick = () => showCreativeModal(el.dataset.creative)));
  if (d.jobs.length && location.hash.startsWith("#painel")) setTimeout(() => location.hash.startsWith("#painel") && loaders.painel(), 4000);
};

/* ---------------- CRIAR ---------------- */
const S = { slots: [null, null], music: null, mode: "moderado", voices: [], project: null, creativeId: null, editingFrom: null, watching: null };

async function loadVoices() {
  try { S.voices = await api("/api/voices"); } catch { S.voices = []; }
  const sel = $("#oVoice");
  const cur = sel.value;
  sel.innerHTML = S.voices.length
    ? S.voices.map((v) => `<option value="${v.id}" ${v.is_default ? "selected" : ""}>${esc(v.name)}${v.is_default ? " (padrão)" : ""} · ${v.type}</option>`).join("")
    : `<option value="">Nenhuma voz cadastrada (aba Vozes)</option>`;
  if (cur && S.voices.some((v) => v.id === cur)) sel.value = cur;
}

function renderSlot(i) {
  const el = $(`.slot[data-slot="${i}"]`);
  const a = S.slots[i];
  el.classList.toggle("filled", !!(a && a.id));
  if (a && a.uploading) {
    el.innerHTML = `<div class="up"><b>Enviando ${esc(a.name)}</b><div class="small">${Math.round(a.p * 100)}%</div><div class="bar"><i style="width:${Math.round(a.p * 100)}%"></i></div></div>`;
    return;
  }
  if (a && a.id) {
    el.innerHTML = `<div class="vid"><video src="${a.url}" ${a.thumb_url ? `poster="${a.thumb_url}"` : ""} controls preload="metadata" playsinline></video>
      <div class="info"><span class="muted small">Vídeo ${i + 1}</span><b title="${esc(a.filename)}">${esc(a.filename)}</b>
      <span class="muted small">${fmtDur(a.duration)} · ${fmtSize(a.size_bytes)}${a.width ? ` · ${a.width}×${a.height}` : ""}</span>
      <div class="btns"><button class="btn sm" data-act="replace" type="button">Substituir</button><button class="btn sm ghost danger" data-act="remove" type="button">Remover</button></div></div></div>`;
    $('[data-act="replace"]', el).onclick = () => pickVideo(i);
    $('[data-act="remove"]', el).onclick = () => removeSlot(i);
    return;
  }
  el.innerHTML = `<div class="drop-in"><b>Vídeo ${i + 1}</b><span>Clique para escolher ou arraste o arquivo aqui</span><span class="small">MP4, MOV ou WEBM</span></div>`;
  $(".drop-in", el).onclick = () => pickVideo(i);
}

function pickVideo(i) {
  if (!$("#declare").checked) { toast("Marque a declaração de direito de uso antes de enviar.", true); return; }
  const inp = document.createElement("input");
  inp.type = "file";
  inp.accept = "video/*";
  inp.onchange = () => inp.files[0] && sendVideo(i, inp.files[0]);
  inp.click();
}

async function sendVideo(i, file) {
  if (!$("#declare").checked) { toast("Marque a declaração de direito de uso antes de enviar.", true); return; }
  const old = S.slots[i];
  S.slots[i] = { uploading: true, name: file.name, p: 0 };
  renderSlot(i);
  updateGen();
  const fd = new FormData();
  fd.append("file", file);
  fd.append("declared", "true");
  try {
    const a = await upload("/api/uploads/video", fd, (p) => { S.slots[i].p = p; renderSlot(i); });
    S.slots[i] = a;
    if (old && old.id) api(`/api/uploads/${old.id}`, { method: "DELETE" }).catch(() => {});
    leaveEditing();
  } catch (e) {
    S.slots[i] = old && old.id ? old : null;
    toast(`Não foi possível enviar o vídeo: ${e.message}`, true);
  }
  renderSlot(i);
  updateGen();
}

function removeSlot(i) {
  const a = S.slots[i];
  S.slots[i] = null;
  if (a && a.id) api(`/api/uploads/${a.id}`, { method: "DELETE" }).catch(() => {});
  leaveEditing();
  renderSlot(i);
  updateGen();
}

$$(".slot").forEach((el) => {
  const i = +el.dataset.slot;
  el.addEventListener("dragover", (e) => { e.preventDefault(); el.classList.add("drag"); });
  el.addEventListener("dragleave", () => el.classList.remove("drag"));
  el.addEventListener("drop", (e) => {
    e.preventDefault();
    el.classList.remove("drag");
    const f = e.dataTransfer.files[0];
    if (f) sendVideo(i, f);
  });
});

function renderMusic() {
  const box = $("#musicBox");
  if (S.music && S.music.uploading) { box.innerHTML = `<div class="muted small">Enviando… ${Math.round(S.music.p * 100)}%</div>`; return; }
  if (S.music) {
    box.innerHTML = `<div class="inline"><audio src="${S.music.url}" controls style="flex:1"></audio><button class="btn sm ghost danger" type="button" id="musicRm">Remover</button></div>`;
    $("#musicRm").onclick = () => { S.music = null; renderMusic(); };
    return;
  }
  box.innerHTML = `<button class="btn sm" type="button" id="musicPick">Escolher música (MP3)</button>`;
  $("#musicPick").onclick = () => {
    const inp = document.createElement("input");
    inp.type = "file";
    inp.accept = "audio/*";
    inp.onchange = async () => {
      const f = inp.files[0];
      if (!f) return;
      S.music = { uploading: true, p: 0 };
      renderMusic();
      const fd = new FormData();
      fd.append("file", f);
      fd.append("declared", "true");
      try { S.music = await upload("/api/uploads/music", fd, (p) => { S.music.p = p; renderMusic(); }); }
      catch (e) { S.music = null; toast(`Música não enviada: ${e.message}`, true); }
      renderMusic();
    };
    inp.click();
  };
}

function syncOptions() {
  $$(".opt-b").forEach((b) => (b.style.display = $("#" + b.dataset.for).checked ? "" : "none"));
  $$(".opt-off").forEach((b) => (b.style.display = $("#" + b.dataset.off).checked ? "none" : "block"));
  const capsOpt = $("#oCaps").closest(".opt");
  $("p", capsOpt).textContent = $("#oNarr").checked ? "Limpas, legíveis e sincronizadas com a fala." : "Sem narração, a legenda mostra a copy na tela.";
}
["#oTitle", "#oNarr", "#oCaps", "#oPrice"].forEach((s) => $(s).addEventListener("change", syncOptions));
$$("#oMode button").forEach((b) => (b.onclick = () => setMode(b.dataset.v)));
function setMode(m) {
  S.mode = m;
  $$("#oMode button").forEach((x) => x.classList.toggle("on", x.dataset.v === m));
}

function collectSettings() {
  return {
    copy_mode: S.mode,
    title_on: $("#oTitle").checked, title_text: $("#oTitleText").value.trim(),
    narration_on: $("#oNarr").checked, voice_id: $("#oVoice").value || null,
    captions_on: $("#oCaps").checked,
    price_on: $("#oPrice").checked, price_text: $("#oPriceText").value.trim(),
    music_asset_id: S.music && S.music.id ? S.music.id : null,
    product_name: $("#pName").value.trim(), product_notes: $("#pNotes").value.trim(),
  };
}
function applySettings(s) {
  setMode(s.copy_mode || "moderado");
  $("#oTitle").checked = s.title_on !== false;
  $("#oTitleText").value = s.title_text || "";
  $("#oNarr").checked = s.narration_on !== false;
  if (s.voice_id) $("#oVoice").value = s.voice_id;
  $("#oCaps").checked = s.captions_on !== false;
  $("#oPrice").checked = !!s.price_on;
  $("#oPriceText").value = s.price_text || "";
  syncOptions();
}

function updateGen() {
  const ready = S.slots.every((a) => a && a.id);
  const busy = !!S.watching;
  $("#genBtn").disabled = !ready || busy;
  $("#genBtn").textContent = S.editingFrom ? "APLICAR E GERAR NOVA VERSÃO" : "GERAR CRIATIVO";
  $("#genHint").textContent = busy ? "Produzindo… acompanhe abaixo." : ready ? (S.editingFrom ? "Gera uma nova versão com estas configurações, usando os mesmos vídeos." : "Tudo pronto.") : "Envie os dois vídeos para começar.";
  $("#newStart").hidden = !(S.project || S.slots.some(Boolean));
}

function leaveEditing() {
  if (!S.editingFrom) return;
  S.editingFrom = null;
  S.project = null;
  $("#editingNote").hidden = true;
  updateGen();
}

$("#genBtn").onclick = async () => {
  const s = collectSettings();
  if (s.price_on && !s.price_text) { toast("Informe o preço ou desligue a opção de preço.", true); return; }
  if (s.narration_on && !s.voice_id) { toast("Cadastre uma voz na aba Vozes ou desligue a narração.", true); return; }
  try {
    if (S.editingFrom) {
      const r = await api(`/api/creatives/${S.editingFrom}/revise`, { method: "POST", json: { action: "ajustes", overrides: s } });
      S.editingFrom = null;
      $("#editingNote").hidden = true;
      watch(r.job_id);
    } else {
      const r = await api("/api/productions", { method: "POST", json: { video_ids: S.slots.map((a) => a.id), settings: s } });
      S.project = r.project_id;
      S.creativeId = null;
      localStorage.setItem("studio.project", r.project_id);
      $("#resultPanel").hidden = true;
      watch(r.job_id);
    }
  } catch (e) { toast(e.message, true); }
};

$("#newStart").onclick = () => {
  S.slots = [null, null];
  S.project = S.creativeId = S.editingFrom = null;
  S.music = null;
  localStorage.removeItem("studio.project");
  localStorage.removeItem("studio.job");
  $("#runPanel").hidden = $("#resultPanel").hidden = true;
  $("#editingNote").hidden = true;
  $("#pName").value = $("#pNotes").value = "";
  applySettings({});
  renderSlot(0); renderSlot(1); renderMusic(); updateGen();
};

function stepsHtml(j, cls = "") {
  const cur = j.status === "succeeded" ? j.stages.length + 1 : j.stage || 0;
  return `<ol class="steps ${cls}">${j.stages.map((s, k) => {
    const n = k + 1;
    const st = n < cur || j.status === "succeeded" ? "done" : n === cur && j.status === "running" ? "now" : "";
    return `<li class="${st}">${n}. ${esc(s)}</li>`;
  }).join("")}</ol>`;
}

function renderRun(j) {
  const p = $("#runPanel");
  p.hidden = false;
  const pct = Math.round((j.progress || 0) * 100);
  const running = ["queued", "running"].includes(j.status);
  const title = j.status === "queued" ? "Na fila…" : running ? "Produzindo seu criativo" : j.status === "failed" ? "A produção parou" : j.status === "cancelled" ? "Produção cancelada" : "Concluído";
  p.innerHTML = `<div class="run-h"><h2>${title}</h2>${running ? `<button class="btn sm ghost" id="cancelJob" type="button">Cancelar</button>` : ""}</div>
    <div class="run-step">${esc(j.step || "")}${running ? ` · ${pct}%` : ""}</div>
    <div class="bar" style="margin-top:10px"><i style="width:${pct}%"></i></div>
    ${stepsHtml(j)}
    ${j.status === "failed" ? `<div class="err">${esc(j.error)}</div><div class="btns" style="margin-top:12px"><button class="btn sm" id="retryJob" type="button">Tentar de novo</button></div>` : ""}`;
  const c = $("#cancelJob");
  if (c) c.onclick = () => api(`/api/jobs/${j.id}/cancel`, { method: "POST" }).catch((e) => toast(e.message, true));
  const r = $("#retryJob");
  if (r) r.onclick = () => $("#genBtn").click();
}

async function watch(jobId) {
  S.watching = jobId;
  localStorage.setItem("studio.job", jobId);
  updateGen();
  $("#runPanel").scrollIntoView({ behavior: "smooth", block: "nearest" });
  const j = await pollJob(jobId, (x) => S.watching === jobId && renderRun(x));
  if (S.watching !== jobId) return;
  S.watching = null;
  localStorage.removeItem("studio.job");
  updateGen();
  if (j.status !== "succeeded") return;
  if (j.result && j.result.needs_confirmation) { renderConfirm(j); return; }
  $("#runPanel").hidden = true;
  S.creativeId = j.creative_id || (j.result && j.result.creative_id);
  await showProduction(j.project_id || S.project, S.creativeId);
  toast("Criativo pronto!");
}

function renderConfirm(j) {
  const p = $("#runPanel");
  p.innerHTML = `<div class="warnbox"><h2>Os dois vídeos parecem não ter relação</h2>
    <p class="muted" style="margin-top:6px">${esc(j.result.reason || "")}</p>
    <p style="margin-top:8px">Juntar vídeos de produtos diferentes costuma deixar o anúncio confuso. O que você quer fazer?</p>
    <div class="btns" style="margin-top:12px"><button class="btn" id="cfYes" type="button">Produzir mesmo assim</button><button class="btn primary" id="cfNo" type="button">Trocar os vídeos</button></div></div>`;
  $("#cfYes").onclick = async () => {
    try { const r = await api(`/api/productions/${j.project_id}/confirm`, { method: "POST" }); watch(r.job_id); }
    catch (e) { toast(e.message, true); }
  };
  $("#cfNo").onclick = () => { p.hidden = true; S.project = null; localStorage.removeItem("studio.project"); $(".slots").scrollIntoView({ behavior: "smooth" }); };
}

async function showProduction(projectId, creativeId) {
  let prod;
  try { prod = await api(`/api/productions/${projectId}`); } catch (e) { toast(e.message, true); return; }
  S.project = prod.id;
  localStorage.setItem("studio.project", prod.id);
  S.slots = [prod.videos[0] || null, prod.videos[1] || null];
  renderSlot(0); renderSlot(1);
  $("#pName").value = prod.settings.product_name || "";
  $("#pNotes").value = prod.settings.product_notes || "";
  const done = prod.creatives.filter((c) => c.video_url);
  const c = done.find((x) => x.id === creativeId) || done[0];
  const running = prod.jobs.find((j) => ["queued", "running"].includes(j.status));
  if (running && S.watching !== running.id) watch(running.id);
  if (!c) { $("#resultPanel").hidden = true; updateGen(); return; }
  S.creativeId = c.id;
  applySettings({ ...prod.settings, ...c.settings });
  renderResult(prod, c, done);
  updateGen();
}

function renderResult(prod, c, versions) {
  const p = $("#resultPanel");
  p.hidden = false;
  const an = prod.analysis;
  const strat = c.strategy || {};
  p.innerHTML = `<div class="run-h"><h2>Criativo pronto · ${esc(prod.name)}</h2><span class="muted small">versão ${c.version} · ${fmtDate(c.created_at)}</span></div>
  ${versions.length > 1 ? `<div class="versions" style="margin-top:10px">${versions.map((v) => `<button class="chip btnchip ${v.id === c.id ? "on" : ""}" data-v="${v.id}" type="button">v${v.version}${v.action && v.action !== "criar" ? " · " + esc(v.action.replace("_", " ")) : ""}</button>`).join("")}</div>` : ""}
  <div class="result" style="margin-top:16px">
    <div><video src="${c.video_url}" ${c.thumb_url ? `poster="${c.thumb_url}"` : ""} controls playsinline preload="metadata"></video></div>
    <div class="side-r">
      <div class="btns">
        <a class="btn primary" href="${c.video_url}" download="${esc((prod.name || "criativo").replace(/[^\w\- ]+/g, "")).trim() || "criativo"}_v${c.version}.mp4">Baixar vídeo</a>
        <button class="btn" data-a="nova" type="button">Gerar nova versão</button>
        <button class="btn" data-a="copy" type="button">Refazer copy</button>
        <button class="btn" data-a="voz" type="button">Alterar narração</button>
        <button class="btn" data-a="cfg" type="button">Editar configurações</button>
      </div>
      <div id="actBox"></div>
      <dl class="kv">
        <dt>Título</dt><dd>${c.title ? esc(c.title) : '<span class="muted">sem título</span>'} <button class="btn sm ghost" data-a="titulo" type="button">editar</button></dd>
        <dt>Estilo de copy</dt><dd>${MODE_LABEL[c.settings.copy_mode] || "-"}</dd>
        <dt>Voz</dt><dd>${esc(c.voice || "-")}</dd>
        <dt>Legendas</dt><dd>${c.settings.captions_on ? "sim" : "não"}</dd>
        <dt>Preço</dt><dd>${c.settings.price_on ? esc(c.settings.price_text) : "não"}</dd>
        <dt>Duração</dt><dd>${fmtDur(c.duration)}</dd>
        ${strat.estrategia ? `<dt>Estratégia</dt><dd>${esc(strat.estrategia)}</dd>` : ""}
      </dl>
      <div class="copy"><span class="lbl">Copy</span>${c.copy.map((l) => `<p><span class="role">${ROLE_LABEL[l.role] || ""}</span>${esc(l.text)}</p>`).join("")}</div>
      ${c.warnings.length ? `<div class="muted small">Observações: ${c.warnings.map((w) => esc(w.message)).join("; ")}</div>` : ""}
      ${an ? `<details class="copy"><summary class="muted">Como a IA uniu os dois vídeos</summary>
        <p style="margin-top:8px"><b>Produto:</b> ${esc(an.produto)}</p><p><b>Relação:</b> ${esc(an.relacao)}</p>
        <p><b>Estratégia:</b> ${esc(an.estrategia)}</p><p><b>Sequência:</b> ${esc(an.sequencia_sugerida)}</p>
        ${an.caracteristicas && an.caracteristicas.length ? `<p><b>Características usadas:</b> ${an.caracteristicas.map(esc).join("; ")}</p>` : ""}
        ${an.cenas_repetidas && an.cenas_repetidas.length ? `<p><b>Cenas repetidas evitadas:</b> ${an.cenas_repetidas.map(esc).join("; ")}</p>` : ""}</details>` : ""}
    </div>
  </div>`;
  $$(".versions [data-v]", p).forEach((b) => (b.onclick = () => renderResult(prod, versions.find((v) => v.id === b.dataset.v), versions)));
  const box = $("#actBox", p);
  const revise = async (action, extra = {}) => {
    try {
      const r = await api(`/api/creatives/${c.id}/revise`, { method: "POST", json: { action, ...extra } });
      box.innerHTML = "";
      watch(r.job_id);
    } catch (e) { toast(e.message, true); }
  };
  $('[data-a="nova"]', p).onclick = () => revise("nova_versao");
  $('[data-a="copy"]', p).onclick = () => {
    box.innerHTML = `<div class="inline"><input id="rcInstr" placeholder="O que mudar? (opcional) Ex.: gancho mais direto, falar do espaço que economiza"><button class="btn primary" id="rcGo" type="button">Refazer</button></div>`;
    $("#rcGo").onclick = () => revise("refazer_copy", { instruction: $("#rcInstr").value });
    $("#rcInstr").focus();
  };
  $('[data-a="voz"]', p).onclick = () => {
    box.innerHTML = `<div class="inline"><select id="rvVoice">${S.voices.map((v) => `<option value="${v.id}">${esc(v.name)} · ${v.type}</option>`).join("")}</select><button class="btn primary" id="rvGo" type="button">Aplicar voz</button></div>`;
    $("#rvGo").onclick = () => revise("alterar_narracao", { overrides: { voice_id: $("#rvVoice").value, narration_on: true } });
  };
  $('[data-a="titulo"]', p).onclick = () => {
    box.innerHTML = `<div class="inline"><input id="rtText" maxlength="40" value="${esc(c.title)}" placeholder="Título (vazio = sem título)"><button class="btn primary" id="rtGo" type="button">Aplicar título</button></div>`;
    $("#rtGo").onclick = () => {
      const t = $("#rtText").value.trim();
      revise("ajustes", { overrides: { title_on: !!t, title_text: t } });
    };
    $("#rtText").focus();
  };
  $('[data-a="cfg"]', p).onclick = () => {
    S.editingFrom = c.id;
    applySettings({ ...prod.settings, ...c.settings });
    const note = $("#editingNote");
    note.hidden = false;
    note.innerHTML = `Editando as configurações da versão ${c.version}. Os mesmos vídeos serão usados. <a class="link" href="#" id="cancelEdit">Cancelar</a>`;
    $("#cancelEdit").onclick = (e) => { e.preventDefault(); S.editingFrom = null; note.hidden = true; updateGen(); };
    updateGen();
    $("#cfgPanel").scrollIntoView({ behavior: "smooth" });
  };
}

function openProduction(projectId, creativeId) {
  closeModal();
  location.hash = "#criar";
  showProduction(projectId, creativeId);
}

loaders.criar = async () => {
  await loadVoices();
  syncOptions();
  updateGen();
};

/* ---------------- ANALISAR ---------------- */
const A = { video: null, prints: [], watching: null };
function renderAVideo() {
  const d = $("#aVideoDrop");
  if (A.video) {
    d.classList.add("filled");
    d.innerHTML = `<input type="file" accept="video/*" id="aVideo" hidden><video src="${URL.createObjectURL(A.video)}" muted preload="metadata"></video>
      <div><b>${esc(A.video.name)}</b><div class="muted small">${fmtSize(A.video.size)}</div><div class="btns" style="margin-top:8px"><button class="btn sm" id="aVidRep" type="button">Substituir</button><button class="btn sm ghost danger" id="aVidRm" type="button">Remover</button></div></div>`;
    $("#aVidRep").onclick = () => $("#aVideo").click();
    $("#aVidRm").onclick = () => { A.video = null; renderAVideo(); };
  } else {
    d.classList.remove("filled");
    d.innerHTML = `<input type="file" accept="video/*" id="aVideo" hidden><div class="drop-in"><b>Escolher vídeo</b><span>ou arraste aqui</span></div>`;
    $(".drop-in", d).onclick = () => $("#aVideo").click();
  }
  $("#aVideo").onchange = (e) => { if (e.target.files[0]) { A.video = e.target.files[0]; renderAVideo(); } };
  updateA();
}
function renderAPrints() {
  $("#aPrintsList").innerHTML = A.prints.map((f, k) => `<div class="th"><img src="${URL.createObjectURL(f)}" alt=""><button type="button" data-k="${k}">×</button></div>`).join("");
  $$("#aPrintsList button").forEach((b) => (b.onclick = () => { A.prints.splice(+b.dataset.k, 1); renderAPrints(); }));
  updateA();
}
function addPrints(files) {
  for (const f of files) if (f.type.startsWith("image/") && A.prints.length < 6) A.prints.push(f);
  renderAPrints();
}
$(".drop-in", $("#aPrintsDrop")).onclick = () => $("#aPrints").click();
$("#aPrints").onchange = (e) => { addPrints(e.target.files); e.target.value = ""; };
[["#aVideoDrop", (fs) => { if (fs[0] && fs[0].type.startsWith("video/")) { A.video = fs[0]; renderAVideo(); } }], ["#aPrintsDrop", addPrints]].forEach(([s, fn]) => {
  const el = $(s);
  el.addEventListener("dragover", (e) => { e.preventDefault(); el.classList.add("drag"); });
  el.addEventListener("dragleave", () => el.classList.remove("drag"));
  el.addEventListener("drop", (e) => { e.preventDefault(); el.classList.remove("drag"); fn(e.dataTransfer.files); });
});
document.addEventListener("paste", (e) => {
  if (!$("#v-analisar").classList.contains("on")) return;
  const files = [...(e.clipboardData || {}).files || []].filter((f) => f.type.startsWith("image/"));
  if (files.length) { addPrints(files); toast("Print colado."); }
});
function updateA() {
  const ok = A.video && A.prints.length;
  $("#aBtn").disabled = !ok || !!A.watching;
  $("#aHint").textContent = A.watching ? "Analisando…" : ok ? "Pronto para analisar. Dica: você também pode colar um print com Ctrl+V." : "Envie o vídeo e pelo menos um print (ou cole com Ctrl+V).";
}
$("#aBtn").onclick = async () => {
  const fd = new FormData();
  fd.append("video", A.video);
  A.prints.forEach((f) => fd.append("metrics", f));
  fd.append("name", $("#aName").value);
  fd.append("notes", $("#aNotes").value);
  const run = $("#aRun");
  run.hidden = false;
  run.innerHTML = `<h2>Enviando arquivos…</h2><div class="bar" style="margin-top:10px"><i id="aUpBar"></i></div>`;
  A.watching = "upload";
  updateA();
  try {
    const r = await upload("/api/analyses", fd, (p) => { const b = $("#aUpBar"); if (b) b.style.width = `${Math.round(p * 100)}%`; });
    watchAnalysis(r.job_id, r.analysis_id);
  } catch (e) {
    A.watching = null;
    run.innerHTML = `<div class="err">${esc(e.message)}</div>`;
    updateA();
  }
};
async function watchAnalysis(jobId, analysisId) {
  A.watching = jobId;
  updateA();
  const run = $("#aRun");
  run.hidden = false;
  $("#aReport").innerHTML = "";
  const j = await pollJob(jobId, (x) => {
    const running = ["queued", "running"].includes(x.status);
    run.innerHTML = `<div class="run-h"><h2>${running ? "Analisando o anúncio" : x.status === "failed" ? "A análise parou" : "Análise concluída"}</h2></div>
      <div class="run-step">${esc(x.step)}</div><div class="bar" style="margin-top:10px"><i style="width:${Math.round(x.progress * 100)}%"></i></div>
      ${stepsHtml(x, "s4")}${x.status === "failed" ? `<div class="err">${esc(x.error)}</div>` : ""}`;
  });
  A.watching = null;
  updateA();
  if (j.status === "succeeded") {
    run.hidden = true;
    await showAnalysis(analysisId);
    loadHistory();
  }
}
const SIT = { bom: "tag-ok", ruim: "tag-bad", mediano: "tag-mid", inconclusivo: "" };
function dots(n) { return `<span class="dots">${[1, 2, 3, 4, 5].map((k) => `<i class="${k <= n ? "f" : ""}"></i>`).join("")}</span>`; }
async function showAnalysis(id) {
  let a;
  try { a = await api(`/api/analyses/${id}`); } catch (e) { toast(e.message, true); return; }
  const r = a.report || {};
  const m = a.metrics || {};
  if (!r.diagnostico_geral) {
    $("#aReport").innerHTML = `<div class="panel"><h2>${esc(a.name)}</h2><p class="muted">Esta análise não terminou. ${a.job && a.job.error ? esc(a.job.error) : ""}</p></div>`;
    return;
  }
  const nv = r.nova_versao || {};
  const color = r.nota_geral >= 7 ? "var(--ok)" : r.nota_geral >= 5 ? "var(--warn)" : "var(--bad)";
  const byArea = {};
  (r.mudancas || []).forEach((x) => (byArea[x.area] = byArea[x.area] || []).push(x));
  $("#aReport").innerHTML = `<div class="report">
    <div class="panel"><div class="rep-top"><div class="score" style="border-color:${color}"><div>${r.nota_geral}<small>de 10</small></div></div>
      <div><span class="lbl">1. Diagnóstico geral · ${esc(a.name)}</span><p>${esc(r.diagnostico_geral)}</p>
      <p class="muted" style="margin-top:8px"><b>Onde o funil trava:</b> ${esc(r.principal_gargalo)}</p>
      <div class="btns" style="margin-top:10px"><button class="btn sm" id="aCopy" type="button">Copiar relatório</button>${a.video_url ? `<a class="btn sm ghost" href="${a.video_url}" target="_blank">Ver vídeo</a>` : ""}</div></div></div></div>
    <div class="panel"><h3>Avaliação do vídeo</h3>${(r.avaliacao_video || []).map((c) => `<div class="crit"><b>${esc(c.criterio)}</b>${dots(c.nota)}<span class="muted">${esc(c.comentario)}</span></div>`).join("")}</div>
    <div class="cols2">
      <div class="panel"><h3>2. O que ficou bom</h3>${(r.pontos_fortes || []).map((x) => `<div class="pt"><b>${esc(x.ponto)}</b><span class="when">${esc(x.momento)}</span><p>${esc(x.por_que)}</p></div>`).join("") || '<p class="muted">-</p>'}</div>
      <div class="panel"><h3>3. O que ficou ruim</h3>${(r.pontos_fracos || []).map((x) => `<div class="pt"><b>${esc(x.ponto)}</b><span class="when">${esc(x.momento)}</span><p>${esc(x.por_que)}</p></div>`).join("") || '<p class="muted">-</p>'}
      ${(r.motivos_abandono || []).length ? `<h3 style="margin-top:12px">Possíveis motivos de abandono</h3><ul class="clean">${r.motivos_abandono.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}</div>
    </div>
    <div class="panel"><h3>4. Análise das métricas</h3>
      ${m.plataforma ? `<p class="muted small">Plataforma: ${esc(m.plataforma)}</p>` : ""}
      <table><thead><tr><th>Métrica</th><th>Valor</th><th>Situação</th><th>O que indica</th></tr></thead><tbody>
      ${(r.leitura_metricas || []).map((x) => `<tr><td>${esc(x.metrica)}</td><td>${esc(x.valor)}</td><td><span class="chip ${SIT[x.situacao] || ""}">${esc(x.situacao)}</span></td><td class="muted">${esc(x.explicacao)}</td></tr>`).join("")}
      </tbody></table>
      ${(m.calculadas || []).length ? `<p class="muted small" style="margin-top:8px">Conferido pela plataforma a partir dos números do print: ${m.calculadas.map((d) => `${esc(d.nome)} ${esc(d.texto)}`).join(" · ")}</p>` : ""}
      <p style="margin-top:12px">${esc(r.analise_metricas)}</p>
      <div class="cols2" style="margin-top:12px">
        <div><h3>Hipóteses para testar</h3><ul class="clean">${(r.hipoteses || []).map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>
        <div><h3>Fatores fora do criativo</h3><ul class="clean">${(r.fatores_fora_do_criativo || []).map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
        ${(r.precisa_de_mais_dados || []).length ? `<h3 style="margin-top:10px">Precisa de mais dados</h3><ul class="clean">${r.precisa_de_mais_dados.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}</div>
      </div></div>
    <div class="panel"><h3>5. O que eu mudaria</h3>${Object.entries(byArea).map(([area, xs]) => `<div class="pt"><span class="chip">${esc(area)}</span>${xs.map((x) => `<div style="margin-top:6px"><b>${esc(x.o_que_mudar)}</b><p>${esc(x.por_que)}</p></div>`).join("")}</div>`).join("")}</div>
    <div class="panel"><h3>6. Nova versão recomendada</h3>
      <dl class="kv"><dt>Novo gancho</dt><dd>${esc(nv.gancho)}</dd><dt>Título</dt><dd>${esc(nv.titulo)}</dd><dt>Narração</dt><dd>${esc(nv.narracao)}</dd></dl>
      <div class="copy" style="margin-top:10px"><span class="lbl">Nova copy</span><p>${esc(nv.copy_completa)}</p></div>
      <table style="margin-top:10px"><thead><tr><th>Tempo</th><th>Imagem</th><th>Fala</th><th>Texto na tela</th></tr></thead><tbody>
      ${(nv.sequencia || []).map((s) => `<tr><td>${esc(s.tempo)}</td><td>${esc(s.imagem)}</td><td>${esc(s.fala)}</td><td class="muted">${esc(s.texto_na_tela)}</td></tr>`).join("")}</tbody></table>
      <h3 style="margin-top:12px">Recomendações de edição</h3><ul class="clean">${(nv.recomendacoes_edicao || []).map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
    </div>
    ${r.transcricao ? `<details class="panel"><summary class="muted">Transcrição do anúncio</summary><p style="margin-top:8px">${esc(r.transcricao)}</p></details>` : ""}
  </div>`;
  $("#aCopy").onclick = () => navigator.clipboard.writeText(reportText(a)).then(() => toast("Relatório copiado."));
  $("#aReport").scrollIntoView({ behavior: "smooth" });
}
function reportText(a) {
  const r = a.report, nv = r.nova_versao || {};
  const L = [`ANÁLISE: ${a.name} (nota ${r.nota_geral}/10)`, "", "1. DIAGNÓSTICO", r.diagnostico_geral, "",
    "2. O QUE FICOU BOM", ...(r.pontos_fortes || []).map((x) => `- ${x.ponto} (${x.momento}): ${x.por_que}`), "",
    "3. O QUE FICOU RUIM", ...(r.pontos_fracos || []).map((x) => `- ${x.ponto} (${x.momento}): ${x.por_que}`), "",
    "4. MÉTRICAS", ...(r.leitura_metricas || []).map((x) => `- ${x.metrica}: ${x.valor} (${x.situacao}) ${x.explicacao}`), r.analise_metricas,
    ...(r.hipoteses || []).map((x) => `- hipótese: ${x}`), "",
    "5. O QUE EU MUDARIA", ...(r.mudancas || []).map((x) => `- [${x.area}] ${x.o_que_mudar}: ${x.por_que}`), "",
    "6. NOVA VERSÃO", `Gancho: ${nv.gancho}`, `Título: ${nv.titulo}`, `Copy: ${nv.copy_completa}`,
    ...(nv.sequencia || []).map((s) => `${s.tempo} | ${s.imagem} | ${s.fala} | ${s.texto_na_tela}`), `Narração: ${nv.narracao}`,
    ...(nv.recomendacoes_edicao || []).map((x) => `- ${x}`)];
  return L.join("\n");
}
async function loadHistory() {
  let xs = [];
  try { xs = await api("/api/analyses"); } catch { /* fora do ar */ }
  $("#aHistory").innerHTML = xs.length ? xs.map((a) => `<div class="item" data-id="${a.id}" data-job="${a.job ? a.job.id : ""}" data-status="${a.job ? a.job.status : ""}">
      <div><b>${esc(a.name)}</b><div class="muted small">${fmtDate(a.created_at)} · ${a.job ? (a.job.status === "succeeded" ? "concluída" : a.job.status === "failed" ? "com erro" : "em andamento") : ""}</div></div>
      <div class="inline">${a.nota_geral != null ? `<span class="chip">${a.nota_geral}/10</span>` : ""}<button class="btn sm ghost danger" data-del="${a.id}" type="button">Excluir</button></div></div>`).join("")
    : `<div class="empty">Nenhuma análise ainda.</div>`;
  $$("#aHistory .item").forEach((el) => (el.onclick = (e) => {
    if (e.target.dataset.del) return;
    if (["queued", "running"].includes(el.dataset.status) && !A.watching) watchAnalysis(el.dataset.job, el.dataset.id);
    else showAnalysis(el.dataset.id);
  }));
  $$("#aHistory [data-del]").forEach((b) => (b.onclick = async () => {
    if (!confirm("Excluir esta análise?")) return;
    await api(`/api/analyses/${b.dataset.del}`, { method: "DELETE" }).catch((e) => toast(e.message, true));
    loadHistory();
  }));
}
loaders.analisar = () => { renderAVideo(); renderAPrints(); loadHistory(); };

/* ---------------- VOZES ---------------- */
const V = { tag: "", q: "", presets: [] };
async function loadVoicesTab() {
  await loadVoices();
  const tags = [...new Set(S.voices.flatMap((v) => v.tags.concat(v.gender ? [v.gender] : [])))].sort();
  $("#vTags").innerHTML = ["", ...tags].map((t) => `<button type="button" class="chip btnchip ${V.tag === t ? "on" : ""}" data-t="${esc(t)}">${t ? esc(t) : "todas"}</button>`).join("");
  $$("#vTags [data-t]").forEach((b) => (b.onclick = () => { V.tag = b.dataset.t; loadVoicesTab(); }));
  const list = S.voices.filter((v) => (!V.tag || v.tags.includes(V.tag) || v.gender === V.tag) && (!V.q || v.name.toLowerCase().includes(V.q)));
  $("#vList").innerHTML = list.length ? list.map((v) => `<div class="voice ${v.is_default ? "def" : ""}" data-id="${v.id}">
      <div class="voice-h"><div><b>${esc(v.name)}</b><div class="muted small">${v.type === "clonada" ? `Voz clonada · autorizada por ${esc(v.consent_holder)}` : `Voz pronta (${esc(v.provider_voice_id)})`}</div></div>${v.is_default ? `<span class="badge">padrão</span>` : ""}</div>
      ${v.description ? `<p class="muted small">${esc(v.description)}</p>` : ""}
      <div class="chips">${[v.gender, ...v.tags.filter((t) => t !== v.gender)].filter(Boolean).map((t) => `<span class="chip">${esc(t)}</span>`).join("")}</div>
      <audio controls preload="none" ${v.sample_url ? `src="${v.sample_url}"` : ""} ${v.sample_url ? "" : "hidden"}></audio>
      <div class="btns">
        <button class="btn sm" data-a="ouvir" type="button">${v.sample_url ? "Gerar amostra de novo" : "Ouvir amostra"}</button>
        ${v.reference_url ? `<a class="btn sm ghost" href="${v.reference_url}" target="_blank">Áudio original</a>` : ""}
        ${v.is_default ? "" : `<button class="btn sm ghost" data-a="padrao" type="button">Definir como padrão</button>`}
        <button class="btn sm ghost" data-a="editar" type="button">Editar</button>
        ${v.type === "clonada" ? `<button class="btn sm ghost" data-a="trocar" type="button">Substituir áudio</button>` : ""}
        <button class="btn sm ghost danger" data-a="excluir" type="button">Excluir</button>
      </div></div>`).join("") : `<div class="empty">Nenhuma voz${V.tag || V.q ? " com esse filtro" : ""}.</div>`;
  $$("#vList .voice").forEach((el) => {
    const v = S.voices.find((x) => x.id === el.dataset.id);
    $$("[data-a]", el).forEach((b) => (b.onclick = () => voiceAction(v, b.dataset.a, el, b)));
  });
}
async function voiceAction(v, a, el, btn) {
  try {
    if (a === "ouvir") {
      btn.disabled = true;
      btn.textContent = "Gerando amostra…";
      const r = await api(`/api/voices/${v.id}/sample`, { method: "POST" });
      const au = $("audio", el);
      au.hidden = false;
      au.src = r.sample_url + "?t=" + Date.now();
      au.play().catch(() => {});
      btn.disabled = false;
      btn.textContent = "Gerar amostra de novo";
      return;
    }
    if (a === "padrao") { await api(`/api/voices/${v.id}/default`, { method: "POST" }); toast(`${v.name} agora é a voz padrão.`); }
    if (a === "excluir") {
      if (!confirm(`Excluir a voz ${v.name}? Os criativos já feitos com ela continuam na galeria.`)) return;
      await api(`/api/voices/${v.id}`, { method: "DELETE" });
    }
    if (a === "editar") { editVoice(v); return; }
    if (a === "trocar") { replaceVoice(v); return; }
    loadVoicesTab();
  } catch (e) {
    toast(e.message, true);
    if (btn) { btn.disabled = false; btn.textContent = "Ouvir amostra"; }
  }
}
function editVoice(v) {
  const sp = (v.params && v.params.speed) || 1;
  openModal(`<h2>Editar voz</h2><div class="row2" style="margin-top:14px">
    <label class="field"><span>Nome</span><input id="evName" value="${esc(v.name)}"></label>
    <label class="field"><span>Gênero</span><select id="evGender"><option value="">-</option>${["feminina", "masculina"].map((g) => `<option ${v.gender === g ? "selected" : ""}>${g}</option>`).join("")}</select></label></div>
    <label class="field"><span>Características (separe por vírgula)</span><input id="evTags" value="${esc(v.tags.join(", "))}" placeholder="calma, jovem, enérgica, grave"></label>
    <label class="field" style="margin-top:12px"><span>Descrição</span><input id="evDesc" value="${esc(v.description)}"></label>
    <label class="field" style="margin-top:12px"><span>Velocidade da fala: <b id="evSpV">${sp.toFixed(2).replace(".", ",")}</b></span><input type="range" id="evSp" min="0.8" max="1.25" step="0.05" value="${sp}"></label>
    <div class="btns" style="margin-top:16px"><button class="btn primary" id="evSave" type="button">Salvar</button></div>`);
  $("#evSp").oninput = (e) => ($("#evSpV").textContent = (+e.target.value).toFixed(2).replace(".", ","));
  $("#evSave").onclick = async () => {
    try {
      await api(`/api/voices/${v.id}`, { method: "PATCH", json: { name: $("#evName").value, gender: $("#evGender").value, description: $("#evDesc").value, tags: $("#evTags").value.split(","), params: { ...(v.params || {}), speed: +$("#evSp").value } } });
      closeModal();
      loadVoicesTab();
    } catch (e) { toast(e.message, true); }
  };
}
function replaceVoice(v) {
  openModal(`<h2>Substituir áudio de ${esc(v.name)}</h2><p class="muted" style="margin-top:6px">Novo áudio da mesma pessoa (${esc(v.consent_holder)}), de 5 a 20 segundos de fala limpa.</p>
    <label class="field" style="margin-top:12px"><span>Áudio (MP3 ou WAV)</span><input type="file" id="rvFile" accept="audio/*"></label>
    <label class="field" style="margin-top:12px"><span>Observação da autorização (opcional)</span><input id="rvNote" placeholder="Ex.: autorizou novo áudio em 12/12"></label>
    <div class="btns" style="margin-top:16px"><button class="btn primary" id="rvSave" type="button">Substituir</button></div>`);
  $("#rvSave").onclick = async () => {
    const f = $("#rvFile").files[0];
    if (!f) { toast("Escolha o áudio.", true); return; }
    const fd = new FormData();
    fd.append("reference_audio", f);
    fd.append("consent_note", $("#rvNote").value);
    try { await upload(`/api/voices/${v.id}/reference`, fd); closeModal(); toast("Áudio substituído."); loadVoicesTab(); }
    catch (e) { toast(e.message, true); }
  };
}
$("#vSearch").oninput = (e) => { V.q = e.target.value.trim().toLowerCase(); loadVoicesTab(); };
$("#vNewBtn").onclick = async () => {
  const f = $("#vForm");
  if (!f.hidden) { f.hidden = true; return; }
  if (!V.presets.length) V.presets = await api("/api/voices/presets").catch(() => []);
  f.hidden = false;
  f.innerHTML = `<div class="seg" id="vfType" style="grid-template-columns:1fr 1fr;max-width:520px">
      <button type="button" data-v="clonada" class="on"><b>Clonar a partir de áudio</b><small>Precisa da autorização da pessoa</small></button>
      <button type="button" data-v="pronta"><b>Voz pronta</b><small>Vozes gratuitas do Kokoro</small></button></div>
    <div id="vfBody" style="margin-top:14px"></div>`;
  const body = $("#vfBody");
  const show = (t) => {
    $$("#vfType button").forEach((b) => b.classList.toggle("on", b.dataset.v === t));
    body.innerHTML = t === "clonada" ? `
      <div class="row2"><label class="field"><span>Nome da voz</span><input id="nvName" placeholder="Ex.: Ana - calma"></label>
      <label class="field"><span>Áudio de referência (5 a 20 s de fala limpa)</span><input type="file" id="nvRef" accept="audio/*"></label></div>
      <div class="row2"><label class="field"><span>Dona ou dono da voz</span><input id="nvHolder" placeholder="Nome completo"></label>
      <label class="field"><span>Quem declara a autorização</span><input id="nvBy" placeholder="Seu nome"></label></div>
      <div class="row2"><label class="field"><span>Como a pessoa autorizou</span><input id="nvNote" placeholder="Ex.: autorização por escrito no WhatsApp em 10/12/2026"></label>
      <label class="field"><span>Termo assinado (opcional)</span><input type="file" id="nvProof"></label></div>
      <div class="row2"><label class="field"><span>Gênero</span><select id="nvGender"><option value="">-</option><option>feminina</option><option>masculina</option></select></label>
      <label class="field"><span>Características (separe por vírgula)</span><input id="nvTags" placeholder="calma, jovem, enérgica"></label></div>
      <p class="muted small">A voz clonada só gera falas novas para anúncios autorizados. Sem a autorização registrada, a plataforma recusa o cadastro.</p>
      <div class="btns" style="margin-top:12px"><button class="btn primary" id="nvSave" type="button">Cadastrar voz</button></div>` : `
      <div class="row2"><label class="field"><span>Voz</span><select id="nvPreset">${V.presets.map((p) => `<option value="${p.provider_voice_id}" data-g="${p.gender}">${esc(p.name)} (${p.gender})</option>`).join("")}</select></label>
      <label class="field"><span>Nome na biblioteca</span><input id="nvName" placeholder="Ex.: Dora - vendas"></label></div>
      <label class="field"><span>Características (separe por vírgula)</span><input id="nvTags" placeholder="natural, calma"></label>
      <div class="btns" style="margin-top:12px"><button class="btn primary" id="nvSave" type="button">Adicionar voz</button></div>`;
    $("#nvSave").onclick = async () => {
      const fd = new FormData();
      fd.append("kind", t);
      fd.append("tags", $("#nvTags").value);
      if (t === "clonada") {
        if (!$("#nvRef").files[0]) { toast("Envie o áudio de referência.", true); return; }
        fd.append("name", $("#nvName").value.trim() || "Nova voz");
        fd.append("reference_audio", $("#nvRef").files[0]);
        fd.append("consent_holder", $("#nvHolder").value);
        fd.append("consent_declared_by", $("#nvBy").value);
        fd.append("consent_note", $("#nvNote").value);
        fd.append("gender", $("#nvGender").value);
        if ($("#nvProof").files[0]) fd.append("consent_proof", $("#nvProof").files[0]);
      } else {
        const opt = $("#nvPreset").selectedOptions[0];
        fd.append("provider_voice_id", opt.value);
        fd.append("gender", opt.dataset.g);
        fd.append("name", $("#nvName").value.trim() || opt.textContent.split(" (")[0]);
      }
      try { await upload("/api/voices", fd); f.hidden = true; toast("Voz cadastrada."); loadVoicesTab(); }
      catch (e) { toast(e.message, true); }
    };
  };
  $$("#vfType button").forEach((b) => (b.onclick = () => show(b.dataset.v)));
  show("clonada");
};
loaders.vozes = loadVoicesTab;

/* ---------------- GALERIA ---------------- */
let gTimer;
async function loadGallery() {
  let xs = [];
  try { xs = await api(`/api/gallery?q=${encodeURIComponent($("#gSearch").value.trim())}`); } catch (e) { toast(e.message, true); }
  $("#gList").innerHTML = xs.length ? xs.map(cardHtml).join("") : `<div class="empty">Nenhum criativo na galeria ainda.</div>`;
  $$("#gList .card").forEach((el) => (el.onclick = () => showCreativeModal(el.dataset.creative, xs.find((x) => x.id === el.dataset.creative))));
}
$("#gSearch").oninput = () => { clearTimeout(gTimer); gTimer = setTimeout(loadGallery, 250); };
loaders.galeria = loadGallery;

async function showCreativeModal(id, c) {
  if (!c || !c.originals) {
    const xs = await api(`/api/gallery`).catch(() => []);
    c = xs.find((x) => x.id === id);
    if (!c) { toast("Criativo não encontrado.", true); return; }
  }
  const s = c.settings || {};
  openModal(`<div class="result"><div><video src="${c.video_url}" controls autoplay playsinline></video></div>
    <div class="side-r"><h2>${esc(c.title || c.product)}</h2>
      <div class="btns"><a class="btn primary" href="${c.video_url}" download>Baixar</a><button class="btn" id="mNew" type="button">Criar nova versão</button><button class="btn ghost" id="mOpen" type="button">Abrir no estúdio</button><button class="btn ghost danger" id="mDel" type="button">Excluir</button></div>
      <dl class="kv"><dt>Criado em</dt><dd>${fmtDate(c.created_at)}</dd><dt>Produto</dt><dd>${esc(c.product)}</dd><dt>Versão</dt><dd>v${c.version}</dd>
        <dt>Voz</dt><dd>${esc(c.voice || "-")}</dd>
        <dt>Configurações</dt><dd>Copy ${MODE_LABEL[s.copy_mode] || "-"} · título ${s.title_on ? "sim" : "não"} · narração ${s.narration_on ? "sim" : "não"} · legendas ${s.captions_on ? "sim" : "não"} · preço ${s.price_on ? esc(s.price_text) : "não"}</dd></dl>
      <div class="copy"><span class="lbl">Copy utilizada</span>${c.copy.map((l) => `<p>${esc(l.text)}</p>`).join("")}</div>
      ${c.originals && c.originals.length ? `<div><span class="lbl">Vídeos originais</span><div class="originals">${c.originals.map((o) => `<a href="${o.url}" target="_blank" title="${esc(o.filename)}"><video src="${o.url}" ${o.thumb_url ? `poster="${o.thumb_url}"` : ""} muted preload="metadata"></video></a>`).join("")}</div></div>` : ""}
    </div></div>`);
  $("#mOpen").onclick = () => openProduction(c.project_id, c.id);
  $("#mNew").onclick = async () => {
    try {
      const r = await api(`/api/creatives/${c.id}/revise`, { method: "POST", json: { action: "nova_versao" } });
      openProduction(c.project_id, c.id);
      watch(r.job_id);
    } catch (e) { toast(e.message, true); }
  };
  $("#mDel").onclick = async () => {
    if (!confirm("Excluir este criativo? O vídeo será apagado.")) return;
    try { await api(`/api/creatives/${c.id}`, { method: "DELETE" }); closeModal(); toast("Criativo excluído."); route(); }
    catch (e) { toast(e.message, true); }
  };
}

/* ---------------- início ---------------- */
renderSlot(0);
renderSlot(1);
renderMusic();
applySettings({});
loadStatus();
loadVoices();
(async () => {
  const job = localStorage.getItem("studio.job");
  const proj = localStorage.getItem("studio.project");
  if (proj) await showProduction(proj).catch(() => localStorage.removeItem("studio.project"));
  if (job && S.watching !== job) {
    const j = await api(`/api/jobs/${job}`).catch(() => null);
    if (j && ["queued", "running"].includes(j.status)) watch(job);
    else localStorage.removeItem("studio.job");
  }
})();
route();
