/* Modo demonstração: imita a API da ferramenta no navegador, com dados de exemplo.
   Usado quando a página abre sem o servidor (ex.: prévia hospedada). Nada sai do navegador. */
window.Demo = (() => {
  const id = () => Math.random().toString(16).slice(2, 14);
  const now = () => new Date().toISOString();
  const clips = ["demo/simples3_cabe_no_quarto.mp4", "demo/simples2_jogo.mp4", "demo/montagem3_cabe_no_ape.mp4"];
  const ideas = [
    ["Espaço pequeno", "Cabe até no quarto", "Quem mora em apartamento precisa ver essa esteira."],
    ["Treinar vendo TV", "Caminhe vendo o jogo", "Celular no suporte, jogo rolando, e você caminhando."],
    ["Falta de tempo", "Sem tempo pra academia?", "Essa esteira dobrável resolve isso dentro de casa."],
    ["Praticidade", "Abre, treina e guarda", "Você abre em segundos e depois dobra e guarda."],
    ["Controle total", "Velocidade no controle", "Pelo controle remoto você ajusta a velocidade sem parar."],
    ["Acompanhar o treino", "Tudo no painel", "O painel mostra tempo, velocidade e calorias."],
    ["Apartamento", "Cabe no apê", "Mora em apartamento e acha que não cabe uma esteira?"],
  ];
  const clipOf = { 0: 0, 1: 1, 6: 2 };

  const s = { products: [], offers: [], assets: [], voices: [], projects: [], creatives: [], jobs: [] };
  const P = "a1b2c3d4e5f6";
  s.products.push({ id: P, name: "Esteira dobrável com controle remoto", category: "Fitness em casa",
    description: "Esteira elétrica dobrável para caminhar e correr em casa.", target_audience: "Quem quer treinar em casa e tem pouco espaço",
    facts: [{ text: "Dobrável, encosta na parede", source: "ficha do fornecedor" },
            { text: "Painel digital com tempo, velocidade e calorias", source: "ficha do fornecedor" },
            { text: "Controle remoto para ajustar a velocidade", source: "vídeo do fornecedor" },
            { text: "Suporte para celular", source: "vídeo do fornecedor" }],
    analysis: {}, created_at: now() });
  s.offers.push({ id: id(), product_id: P, active: true, show_price: true, original_price: 1899.9, promo_price: 1299.9,
    discount_pct: 31, free_shipping: true, conditions: "em até 12x", limited_stock: false, limited_stock_evidence: "", valid_until: null });
  ["esteira_sala.mp4", "esteira_dobrando.mp4", "esteira_painel.mp4"].forEach((f, i) => s.assets.push({ id: id(), product_id: P,
    kind: "video", filename: f, duration: [42.1, 31.4, 27.9][i], origin: "supplier", authorization_status: "authorized",
    authorized_by: "Fornecedor", authorization_note: "vídeos enviados pelo fornecedor para divulgação", created_at: now() }));
  const V1 = id(), V2 = id(), V3 = id();
  s.voices.push({ id: V1, name: "Dora", provider: "kokoro", provider_voice_id: "pf_dora", gender: "feminino", language: "pt-BR", consent_holder: "", active: true, created_at: now() });
  s.voices.push({ id: V2, name: "Alex", provider: "kokoro", provider_voice_id: "pm_alex", gender: "masculino", language: "pt-BR", consent_holder: "", active: true, created_at: now() });
  s.voices.push({ id: V3, name: "Voz da Ana (exemplo)", provider: "chatterbox", provider_voice_id: "", gender: "feminino", language: "pt-BR",
    consent_holder: "Ana (exemplo)", consent_declared_by: "Leonardo", consent_note: "autorização por escrito no WhatsApp", consent_at: now(), active: true, created_at: now() });
  const PR = id();
  s.projects.push({ id: PR, product_id: P, name: "Lote de dezembro", created_at: now(),
    settings: { copy_mode: "moderado", edit_style: "natural", voice_ids: [V1, V2], voice_strategy: "alternar", show_price: true } });
  const seed = [[0, "legenda", V1], [1, "oferta", V2], [6, "legenda", V3]];
  seed.forEach(([k, layout, v], i) => s.creatives.push(mkCreative(PR, i + 1, k, layout, v, clips[i])));
  s.jobs.push({ id: id(), kind: "generate", project_id: PR, creative_id: null, status: "succeeded", progress: 1,
    step: "concluído", error: "", created_at: new Date(Date.now() - 36e5).toISOString(), params: { count: 3 }, result: {} });

  function mkCreative(project_id, slot, k, layout, voice_id, url) {
    const [angle, title, hook] = ideas[k % ideas.length];
    return { id: id(), project_id, slot, version: 1, angle, created_at: now(), output_key: url ? "x" : null, video_url: url || null,
      settings: { layout, voice_id, mode: "moderado" },
      script: { angle, title, badge: layout === "oferta" ? "De R$ 1.899,90 por R$ 1.299,90" : "", lines: [{ text: hook, role: "hook" }] } };
  }

  // ---------- simulação das tarefas ----------
  const timers = {};
  function runJob(job, steps, ms, done) {
    job.status = "queued"; job.progress = 0; job.step = "na fila";
    let i = -1;
    const tick = () => {
      if (job.cancel_requested) { job.status = "cancelled"; job.step = "cancelado"; return; }
      i++;
      if (i >= steps.length) { job.status = "succeeded"; job.progress = 1; job.step = "concluído"; done && done(); return; }
      job.status = "running"; job.step = steps[i][0]; job.progress = steps[i][1];
      timers[job.id] = setTimeout(tick, ms);
    };
    timers[job.id] = setTimeout(tick, 500);
  }
  const produceSteps = (n = 6) => [...Array(n)].map((_, i) => [`gerando narração ${i + 1}/${n}`, 0.05 + 0.4 * (i + 1) / n])
    .concat([["montando cenas", 0.47], ["gerando legendas", 0.5], ["renderizando vídeo", 0.62], ["renderizando vídeo", 0.78], ["renderizando vídeo", 0.92], ["salvando arquivos", 0.98]]);
  let clipK = 0, running = 0;
  const queue = [];
  function produce(c) {
    const job = { id: id(), kind: "produce", creative_id: c.id, project_id: c.project_id, status: "queued", progress: 0, step: "na fila", error: "", created_at: now(), params: {}, result: {} };
    s.jobs.unshift(job);
    queue.push(() => { running++; runJob(job, produceSteps(), 650, () => { const k = ideas.findIndex(x => x[0] === c.angle); c.video_url = clips[clipOf[k] ?? clipK++ % clips.length]; c.output_key = "x"; });
      const w = setInterval(() => { if (["succeeded", "cancelled", "failed"].includes(job.status)) { clearInterval(w); running--; pump(); } }, 300); });
    pump();
    return job.id;
  }
  function pump() { while (running < 2 && queue.length) queue.shift()(); }

  function generate(pid, body) {
    const p = s.projects.find(x => x.id === pid);
    const layouts = body.layouts || Array(body.count || 3).fill(null);
    const n = layouts.length;
    const job = { id: id(), kind: "generate", project_id: pid, creative_id: null, params: body, result: {}, error: "", created_at: now() };
    s.jobs.unshift(job);
    const nA = s.assets.filter(a => a.product_id === p.product_id).length;
    const steps = [["analisando o produto", 0.05]].concat([...Array(nA)].map((_, k) => [`analisando vídeo ${k + 1}/${nA}`, 0.1 + 0.4 * k / nA]), [[`criando ${n} estratégias e roteiros`, 0.55], [`criando ${n} estratégias e roteiros`, 0.8]]);
    runJob(job, steps, 700, () => {
      const vids = p.settings.voice_ids || [];
      let slot = Math.max(0, ...s.creatives.filter(c => c.project_id === pid).map(c => c.slot));
      const off = Math.floor(Math.random() * ideas.length), made = [];
      layouts.forEach((l, k) => {
        const v = vids.length ? (p.settings.voice_strategy === "sortear" ? vids[Math.floor(Math.random() * vids.length)] : vids[k % vids.length]) : null;
        const c = mkCreative(pid, ++slot, off + k, l, v, null);
        c.settings.mode = body.mode || p.settings.copy_mode;
        s.creatives.push(c); made.push(c);
      });
      job.result = { creative_ids: made.map(c => c.id) };
      if (body.produce !== false) job.result.produce_job_ids = made.map(produce);
    });
    return job;
  }

  // ---------- roteador ----------
  const clone = o => JSON.parse(JSON.stringify(o));
  const err = (status, detail) => { const e = new Error(detail); e.status = status; throw e; };
  const fd = f => { const o = {}; if (f instanceof FormData) for (const [k, v] of f) o[k] = v; return o; };

  async function req(method, path, body) {
    await new Promise(r => setTimeout(r, 120));
    const [p, qs] = path.split("?"); const q = new URLSearchParams(qs || "");
    const m = (re) => p.match(re);
    let r;
    if (method === "GET" && p === "/health") return { ok: true, app: "criativo", demo: true };
    if (method === "GET" && p === "/products") return clone(s.products.map(x => ({ ...x, offer: s.offers.find(o => o.product_id === x.id && o.active) || null })));
    if (method === "POST" && p === "/products") { const x = { id: id(), analysis: {}, created_at: now(), ...body }; s.products.unshift(x); return clone(x); }
    if ((r = m(/^\/products\/(\w+)$/)) && method === "GET") { const x = s.products.find(y => y.id === r[1]) || err(404, "Produto não encontrado"); return clone({ ...x, offers: s.offers.filter(o => o.product_id === x.id) }); }
    if ((r = m(/^\/products\/(\w+)$/)) && method === "PATCH") { const x = s.products.find(y => y.id === r[1]); Object.assign(x, body); return clone(x); }
    if ((r = m(/^\/products\/(\w+)\/offer$/)) && method === "PUT") { s.offers.forEach(o => { if (o.product_id === r[1]) o.active = false; }); const o = { id: id(), product_id: r[1], active: true, ...body }; s.offers.push(o); return clone(o); }
    if (method === "GET" && p === "/assets") return clone(s.assets.filter(a => !q.get("product_id") || a.product_id === q.get("product_id")));
    if (method === "POST" && p === "/assets/upload") { const f = fd(body); if (!f.authorized_by) err(422, "informe quem autorizou o uso do vídeo"); const a = { id: id(), product_id: f.product_id, kind: "video", filename: f.file?.name || "video.mp4", duration: null, origin: f.origin, authorization_status: "authorized", authorized_by: f.authorized_by, authorization_note: f.authorization_note, created_at: now() }; s.assets.push(a); return clone(a); }
    if (method === "GET" && p === "/voices") return clone(s.voices.filter(v => v.active));
    if (method === "POST" && p === "/voices") { const f = fd(body); let v;
      if (f.reference_audio) { if (!f.consent_holder) err(422, "informe o nome da pessoa dona da voz"); if (!f.consent_proof && !(f.consent_declared_by && f.consent_note)) err(422, "registre a autorização: envie o termo ou descreva como a pessoa autorizou e quem declara");
        v = { id: id(), name: f.name, provider: "chatterbox", provider_voice_id: "", gender: f.gender, language: "pt-BR", consent_holder: f.consent_holder, consent_declared_by: f.consent_declared_by, consent_note: f.consent_note, consent_at: now(), active: true, created_at: now() };
      } else v = { id: id(), name: f.name, provider: f.provider || "kokoro", provider_voice_id: f.provider_voice_id, gender: f.gender || "", language: "pt-BR", consent_holder: "", active: true, created_at: now() };
      s.voices.push(v); return clone(v); }
    if ((r = m(/^\/voices\/(\w+)$/)) && method === "DELETE") { const v = s.voices.find(y => y.id === r[1]); v.active = false; return clone(v); }
    if (method === "GET" && p === "/projects") return clone(s.projects.filter(x => !q.get("product_id") || x.product_id === q.get("product_id")));
    if (method === "POST" && p === "/projects") { const x = { id: id(), created_at: now(), settings: {}, ...body }; s.projects.unshift(x); return clone(x); }
    if ((r = m(/^\/projects\/(\w+)\/settings$/)) && method === "PATCH") { const x = s.projects.find(y => y.id === r[1]); x.settings = { ...x.settings, ...body }; return clone(x); }
    if ((r = m(/^\/projects\/(\w+)\/generate$/)) && method === "POST") return clone(generate(r[1], body));
    if (method === "GET" && p === "/creatives") return clone(s.creatives.filter(c => !q.get("project_id") || c.project_id === q.get("project_id")).slice().reverse());
    if (method === "GET" && p === "/jobs") return clone(s.jobs.slice(0, +(q.get("limit") || 30)));
    if ((r = m(/^\/jobs\/(\w+)$/)) && method === "GET") return clone(s.jobs.find(j => j.id === r[1]) || err(404, "tarefa não encontrada"));
    if ((r = m(/^\/jobs\/(\w+)\/cancel$/)) && method === "POST") { const j = s.jobs.find(y => y.id === r[1]); j.cancel_requested = true;
      if (j.status === "queued" || j.status === "running") { clearTimeout(timers[j.id]); j.status = "cancelled"; j.step = "cancelado";
        (j.result.produce_job_ids || []).forEach(pid => { const pj = s.jobs.find(y => y.id === pid); if (pj && !["succeeded", "failed"].includes(pj.status)) { pj.cancel_requested = true; } }); }
      return clone(j); }
    err(404, "rota não existe na demonstração: " + method + " " + p);
  }
  return { req };
})();
