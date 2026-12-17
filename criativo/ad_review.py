"""Analisar criativo: a IA assiste ao anúncio, lê os prints das métricas e cruza as duas coisas.

1. Leitura das métricas: a IA lê os números dos prints (leitura de imagem) e a plataforma recalcula
   o que dá para conferir (CTR, CPC, CPM, CPA, ROAS) a partir dos números brutos.
2. Análise do vídeo: quadros com o tempo de cada um (mais densos nos 3 primeiros segundos) e o áudio.
3. Relatório: diagnóstico, pontos fortes e fracos, leitura das métricas com hipóteses, mudanças concretas
   e uma nova versão recomendada.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from pydantic import BaseModel, Field

from .config import get_settings
from .db import session_scope
from .intel.llm import get_llm, image_block, supports_audio
from .jobs import JobReporter
from .media.ffmpeg import Cancelled, extract_audio_mp3, probe
from .models import AdAnalysis, Job, JobStatus
from .storage import get_storage

ANALYSIS_STAGES = ["Lendo as métricas", "Assistindo ao vídeo", "Cruzando vídeo e métricas", "Relatório pronto"]


# ---------- esquemas ----------

class MetricRead(BaseModel):
    nome: str = Field(description="nome como aparece no print (ex.: 'CTR (todos)', 'Custo por resultado')")
    chave: str = Field(description=(
        "uma de: ctr, cpc, cpm, cpa, roas, investimento, impressoes, cliques, compras, conversoes, alcance, "
        "frequencia, visualizacoes, receita, outra"))
    valor_texto: str = Field(description="valor exatamente como está escrito no print")
    valor: float | None = Field(description="valor numérico (ex.: 'R$ 1.234,56' -> 1234.56; '1,8%' -> 1.8)")
    periodo_ou_contexto: str = Field(description="campanha, conjunto, período ou coluna, se aparecer; senão vazio")


class MetricsRead(BaseModel):
    plataforma: str = Field(description="TikTok Ads, Kwai Ads, Meta Ads... ou 'não identificada'")
    metricas: list[MetricRead]
    observacoes: str = Field(description="o que não deu para ler ou está ambíguo")


class Criterio(BaseModel):
    criterio: str
    nota: int = Field(description="1 a 5")
    comentario: str = Field(description="específico deste vídeo, citando o momento (ex.: 0-3s)")


class Ponto(BaseModel):
    ponto: str
    momento: str = Field(description="trecho do vídeo (ex.: '0:00-0:03') ou 'geral'")
    por_que: str = Field(description="por que ajuda ou prejudica o desempenho")


class LeituraMetrica(BaseModel):
    metrica: str
    valor: str
    situacao: str = Field(description="bom, ruim, mediano ou inconclusivo")
    explicacao: str


class Mudanca(BaseModel):
    area: str = Field(description="copy, cenas, narracao, titulo ou edicao")
    o_que_mudar: str
    por_que: str


class CenaNova(BaseModel):
    tempo: str = Field(description="ex.: '0-3s'")
    imagem: str = Field(description="o que aparece (usando cenas do vídeo atual quando possível)")
    fala: str
    texto_na_tela: str


class NovaVersao(BaseModel):
    gancho: str
    titulo: str
    copy_completa: str
    sequencia: list[CenaNova]
    narracao: str = Field(description="direção de voz: tom, ritmo, energia")
    recomendacoes_edicao: list[str]


class AdReport(BaseModel):
    diagnostico_geral: str
    nota_geral: int = Field(description="0 a 10")
    principal_gargalo: str = Field(description="onde o funil parece travar: atenção, clique, conversão ou dados insuficientes")
    transcricao: str = Field(description="o que é falado no vídeo; vazio se não houver áudio")
    avaliacao_video: list[Criterio]
    pontos_fortes: list[Ponto]
    pontos_fracos: list[Ponto]
    motivos_abandono: list[str]
    leitura_metricas: list[LeituraMetrica]
    analise_metricas: str = Field(description="o que os números indicam em conjunto, cruzado com o vídeo")
    hipoteses: list[str] = Field(description="hipóteses a testar, cada uma com como testar")
    fatores_fora_do_criativo: list[str] = Field(description="público, oferta, página, campanha, orçamento...")
    precisa_de_mais_dados: list[str]
    mudancas: list[Mudanca]
    nova_versao: NovaVersao


CRITERIOS = ["Primeiros segundos", "Força do gancho", "Clareza da copy", "Qualidade da narração",
             "Apresentação do produto", "Continuidade das cenas", "Ritmo da edição", "Clareza dos benefícios",
             "Desejo despertado", "Chamada para ação", "Duração do anúncio"]

SYSTEM = """\
Você é um analista sênior de anúncios de performance em vídeo (TikTok Ads, Kwai Ads, Meta Ads) no Brasil.
Sua análise é específica, honesta e prática. Você assiste ao vídeo, entende a estrutura e cruza com os números.
Regras:
- Nunca atribua automaticamente todo problema ao criativo. Resultados dependem de público, campanha, oferta,
  preço, página de destino, orçamento, tempo de veiculação e volume de dados. Diga quando o volume é pequeno.
- CTR baixo aponta primeiro para os primeiros segundos, o gancho e a demora em mostrar o produto.
  CTR bom com poucas vendas aponta para oferta, argumento, expectativa criada pelo anúncio e experiência de compra.
  CPM alto pode ser público, leilão ou criativo com baixa retenção.
- Referências de mercado variam por nicho e plataforma: use-as como orientação e diga isso.
- Não invente números: use só os lidos nos prints. Se algo não estiver no print, diga que falta.
- As recomendações respeitam o produto real (nada de funcionalidade ou promessa inventada).
- Escreva em português do Brasil, frases curtas, sem jargão desnecessário.
"""


# ---------- cálculo ----------

def derived_metrics(read: MetricsRead) -> list[dict]:
    """Recalcula indicadores a partir dos números brutos lidos, quando possível."""
    v: dict[str, float] = {}
    for m in read.metricas:
        if m.valor is not None and m.chave not in v:
            v[m.chave] = m.valor
    out = []

    def add(key: str, label: str, value: float, fmt: str) -> None:
        out.append({"chave": key, "nome": label, "valor": round(value, 4), "texto": fmt})

    def brl(x: float) -> str:
        return "R$ " + f"{x:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")

    imp, cli, inv = v.get("impressoes"), v.get("cliques"), v.get("investimento")
    conv = v.get("compras") or v.get("conversoes")
    if imp and cli is not None:
        add("ctr", "CTR (calculado)", 100 * cli / imp, f"{100 * cli / imp:.2f}%".replace(".", ","))
    if inv is not None and cli:
        add("cpc", "CPC (calculado)", inv / cli, brl(inv / cli))
    if inv is not None and imp:
        add("cpm", "CPM (calculado)", 1000 * inv / imp, brl(1000 * inv / imp))
    if inv is not None and conv:
        add("cpa", "CPA (calculado)", inv / conv, brl(inv / conv))
    if inv and v.get("receita") is not None:
        add("roas", "ROAS (calculado)", v["receita"] / inv, f"{v['receita'] / inv:.2f}".replace(".", ","))
    if cli and conv is not None:
        add("taxa_conversao", "Conversão do clique (calculado)", 100 * conv / cli, f"{100 * conv / cli:.2f}%".replace(".", ","))
    return out


# ---------- quadros ----------

def sample_ad_frames(video: Path, duration: float, out_dir: Path, max_frames: int = 40) -> list[tuple[float, Path]]:
    """Mais quadros no começo (onde a pessoa decide se continua) e o resto distribuído."""
    out_dir.mkdir(parents=True, exist_ok=True)
    times = [t / 2 for t in range(0, 7) if t / 2 < duration]  # 0 a 3 s, a cada 0,5 s
    rest = max_frames - len(times)
    if duration > 3.2 and rest > 0:
        step = max(0.8, (duration - 3.2) / rest)
        t = 3.5
        while t < duration - 0.1 and len(times) < max_frames:
            times.append(round(t, 2))
            t += step
    frames = []
    for i, t in enumerate(times):
        p = out_dir / f"q{i:03d}.jpg"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1",
                        "-vf", "scale=360:-2", "-q:v", "5", str(p)], check=True)
        if p.exists():
            frames.append((t, p))
    return frames


def _as_jpeg(src: Path, out: Path) -> Path:
    """Prints em PNG/WEBP/HEIC viram JPEG nítido (a IA lê melhor e o envio fica menor)."""
    from PIL import Image

    img = Image.open(src).convert("RGB")
    if max(img.size) > 2000:
        img.thumbnail((2000, 2000))
    img.save(out, "JPEG", quality=92)
    return out


# ---------- tarefa ----------

def create_analysis(video: Path, video_name: str, metric_images: list[tuple[Path, str]], name: str, notes: str) -> tuple[str, str]:
    if not metric_images:
        raise ValueError("envie pelo menos um print das métricas")
    info = probe(video)
    if not info["width"]:
        raise ValueError("o arquivo do anúncio não é um vídeo")
    st = get_storage()
    with session_scope() as db:
        a = AdAnalysis(name=name.strip()[:200] or Path(video_name).stem, notes=notes.strip()[:2000],
                       video_key="", video_filename=video_name, duration=info["duration"])
        db.add(a)
        db.flush()
        a.video_key = st.put_file(video, f"analyses/{a.id}/anuncio{Path(video_name).suffix.lower() or '.mp4'}")
        keys = []
        for k, (img, fname) in enumerate(metric_images):
            keys.append(st.put_file(img, f"analyses/{a.id}/metricas_{k + 1}{Path(fname).suffix.lower() or '.png'}"))
        a.metrics_keys = keys
        job = Job(kind="analysis", params={"analysis_id": a.id}, status=JobStatus.QUEUED)
        db.add(job)
        db.flush()
        a.job_id = job.id
        analysis_id, job_id = a.id, job.id
    from .runner import submit

    submit("analysis", job_id)
    return analysis_id, job_id


def run_ad_analysis(job_id: str) -> None:
    rep = JobReporter(job_id)
    work = get_settings().work_dir / job_id
    try:
        rep.start()
        with session_scope() as db:
            job = db.get(Job, job_id)
            a = db.get(AdAnalysis, job.params["analysis_id"])
            video_key, metrics_keys, notes, duration = a.video_key, list(a.metrics_keys), a.notes, a.duration or 0.0
            analysis_id = a.id
        st = get_storage()
        work.mkdir(parents=True, exist_ok=True)
        video = st.get_file(video_key, work / f"anuncio{Path(video_key).suffix}")
        prints = []
        for k, key in enumerate(metrics_keys):
            raw = st.get_file(key, work / f"print_{k}{Path(key).suffix}")
            prints.append(_as_jpeg(raw, work / f"print_{k}.jpg"))
        llm = get_llm()

        # 1. leitura dos prints
        rep.progress("lendo os números dos prints", 0.1, stage=1)
        content: list[dict] = []
        for k, p in enumerate(prints):
            content += image_block(p, f"Print {k + 1} das métricas do anúncio:")
        content.append({"type": "text", "text": (
            "Leia todas as métricas visíveis nos prints (CTR, CPC, CPM, CPA/custo por resultado, ROAS, investimento/"
            "valor gasto, impressões, cliques, compras, conversões, alcance, frequência, visualizações, receita...). "
            "Copie o valor exatamente como está escrito e converta para número. Não invente nada que não esteja visível."
            + (f"\nContexto informado pelo anunciante: {notes}" if notes else ""))})
        read = llm.structured(SYSTEM + "\nTarefa: ler as métricas de prints de gerenciadores de anúncios.",
                              content, MetricsRead, effort="medium")
        derived = derived_metrics(read)
        with session_scope() as db:
            db.get(AdAnalysis, analysis_id).metrics = {**read.model_dump(), "calculadas": derived}
        if rep.should_cancel():
            raise Cancelled()

        # 2 e 3. vídeo + métricas juntos
        rep.progress("assistindo ao anúncio", 0.35, stage=2)
        frames = sample_ad_frames(video, duration, work / "quadros")
        content = [{"type": "text", "text": f"Anúncio em vídeo de {duration:.1f}s. Quadros em ordem, com o tempo de cada um:"}]
        for t, p in frames:
            content += image_block(p, f"t={t:.1f}s")
        if supports_audio(llm):
            mp3 = extract_audio_mp3(video, work / "audio.mp3")
            if mp3 is not None:
                content += [{"type": "text", "text": "Áudio do anúncio (narração e música):"},
                            {"type": "audio", "path": str(mp3)}]
            else:
                content.append({"type": "text", "text": "O vídeo não tem áudio."})
        else:
            content.append({"type": "text", "text": (
                "O provedor de IA atual não ouve áudio: avalie narração e copy pelo que aparece na tela e diga isso.")})
        for k, p in enumerate(prints):
            content += image_block(p, f"Print {k + 1} das métricas:")
        content.append({"type": "text", "text": (
            "Métricas lidas dos prints:\n" + "\n".join(
                f"- {m.nome}: {m.valor_texto}" + (f" ({m.periodo_ou_contexto})" if m.periodo_ou_contexto else "")
                for m in read.metricas)
            + ("\nRecalculadas a partir dos números brutos:\n" + "\n".join(f"- {d['nome']}: {d['texto']}" for d in derived)
               if derived else "")
            + (f"\nObservações da leitura: {read.observacoes}" if read.observacoes else "")
            + (f"\nContexto informado pelo anunciante: {notes}" if notes else ""))})
        content.append({"type": "text", "text": (
            "Faça a análise completa cruzando o vídeo com as métricas. Avalie cada critério com nota de 1 a 5: "
            + ", ".join(CRITERIOS) + ". "
            "Identifique o que está bom, ruim ou inconclusivo nos números e por quê. "
            "Explique o que no vídeo pode explicar os números e o que provavelmente está fora do criativo. "
            "Depois proponha mudanças concretas (copy, cenas, narração, título, edição) e uma nova versão completa "
            "do criativo: novo gancho, título, copy inteira, sequência de cenas com tempos, direção da narração e "
            "recomendações de edição. A nova versão usa o produto real que aparece no vídeo.")})
        rep.progress("cruzando o vídeo com as métricas", 0.55, stage=3)
        report = llm.structured(SYSTEM + "\nTarefa: analisar um anúncio em vídeo junto com as métricas dele.",
                                content, AdReport, effort="high")
        with session_scope() as db:
            db.get(AdAnalysis, analysis_id).report = report.model_dump()
            db.get(Job, job_id).result = {"analysis_id": analysis_id}
        rep.progress("relatório pronto", 1.0, stage=4)
        rep.succeed()
    except Cancelled:
        rep.cancelled()
    except Exception as e:
        from .studio import _friendly

        rep.fail(_friendly(e))
    finally:
        shutil.rmtree(work, ignore_errors=True)
