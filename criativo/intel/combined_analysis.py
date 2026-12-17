"""União inteligente de dois vídeos: entende como os dois materiais funcionam juntos.

Depois que cada vídeo foi dividido em cenas (video_analysis), esta etapa olha os dois ao mesmo tempo:
- confirma se mostram o mesmo produto (se não, a plataforma avisa antes de produzir);
- levanta as características reais do produto (vistas na imagem ou ditas no áudio original);
- aponta cenas repetidas, fracas ou desnecessárias, e as melhores cenas para gancho;
- transcreve a fala original, só para garantir depois que a copy nova não a copia;
- propõe a estratégia de venda e a sequência que une os dois vídeos.
"""
from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from pydantic import BaseModel, Field

from ..media.ffmpeg import extract_audio_mp3
from ..models import Asset
from .llm import LLM, get_llm, image_block, supports_audio
from .principles import PRINCIPIOS

MAX_KEYFRAMES_PER_VIDEO = 14


class SceneRef(BaseModel):
    video: str = Field(description="V1 ou V2")
    cena: int = Field(description="número da cena")
    motivo: str = Field(description="por quê, em poucas palavras")


class CombinedAnalysis(BaseModel):
    mesmo_produto: bool = Field(description="os dois vídeos mostram o mesmo produto (mesmo modelo)?")
    relacao: str = Field(description="como os dois vídeos se relacionam e se complementam (ou por que não combinam)")
    confianca: int = Field(description="1 a 5: certeza de que é o mesmo produto")
    produto: str = Field(description="nome curto do produto como o consumidor chamaria (ex.: 'esteira elétrica dobrável')")
    categoria: str
    o_que_acontece: str = Field(description="resumo do que cada vídeo mostra")
    caracteristicas: list[str] = Field(description=(
        "características reais e verificáveis do produto, vistas na imagem ou ditas claramente no áudio original. "
        "Uma por item, curtas. Nada de suposição"))
    origem_caracteristicas: list[str] = Field(description="para cada característica, de onde veio (ex.: 'V1 cena 2', 'áudio V2')")
    beneficios: list[str] = Field(description="benefícios para o consumidor que decorrem das características")
    publico: str
    falas_originais: list[str] = Field(description=(
        "transcrição fiel das falas do áudio original de cada vídeo e dos textos escritos na imagem, "
        "prefixados com V1/V2. Vazio se não houver"))
    cenas_repetidas: list[str] = Field(description="pares de cenas que mostram praticamente a mesma coisa")
    descartar: list[SceneRef] = Field(description="cenas a evitar: repetidas, fracas, confusas ou fora do assunto")
    melhores_ganchos: list[SceneRef] = Field(description="as cenas que mais chamam atenção para abrir o anúncio")
    estrategia: str = Field(description="estratégia de venda: ângulo principal, desejo a despertar e argumento de compra")
    sequencia_sugerida: str = Field(description="ordem sugerida das cenas dos dois vídeos, com o papel de cada uma")


def _keyframes(video: Path, scenes: list[dict], label: str, out_dir: Path) -> list[tuple[str, Path]]:
    out_dir.mkdir(parents=True, exist_ok=True)
    idx = list(range(len(scenes)))
    if len(idx) > MAX_KEYFRAMES_PER_VIDEO:
        step = len(idx) / MAX_KEYFRAMES_PER_VIDEO
        idx = [idx[int(k * step)] for k in range(MAX_KEYFRAMES_PER_VIDEO)]
    frames = []
    for i in idx:
        sc = scenes[i]
        t = (float(sc["start"]) + float(sc["end"])) / 2
        p = out_dir / f"{label}_c{i:02d}.jpg"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1",
                        "-vf", "scale=360:-2", "-q:v", "5", str(p)], check=True)
        if p.exists():
            frames.append((f"{label} cena {i} ({sc['start']:.1f}-{sc['end']:.1f}s)", p))
    return frames


def describe_video(label: str, asset: Asset) -> str:
    an = asset.analysis or {}
    lines = [f"{label} ({asset.filename}, {asset.duration or 0:.1f}s). Produto visível: {an.get('produto_identificado', '?')}.",
             f"Resumo: {an.get('resumo', '-')}", f"Sequência: {an.get('sequencia', '-')}"]
    if an.get("problemas"):
        lines.append("Problemas: " + "; ".join(an["problemas"]))
    for i, sc in enumerate(asset.scenes or []):
        lines.append(f"  cena {i}: {sc['start']:.1f}-{sc['end']:.1f}s | {sc.get('description', '')}"
                     f" | qualidade {sc.get('quality', '?')} | tags: {', '.join(sc.get('tags', []))}")
    return "\n".join(lines)


def analyze_pair(videos: list[tuple[str, Asset, Path]], product_hint: str = "", notes: str = "",
                 llm: LLM | None = None) -> CombinedAnalysis:
    """videos: [(rótulo, material já analisado, arquivo local)]."""
    llm = llm or get_llm()
    with tempfile.TemporaryDirectory() as tmp:
        tmpd = Path(tmp)
        content: list[dict] = [{"type": "text", "text": (
            "Você recebeu dois vídeos enviados pelo anunciante para virar UM anúncio só. "
            + (f"O anunciante diz que o produto é: {product_hint}. " if product_hint else "")
            + (f"Informações do anunciante sobre o produto: {notes}. " if notes else "")
            + "Abaixo, as cenas de cada vídeo (já analisadas) e um quadro de cada cena.")}]
        content.append({"type": "text", "text": "\n\n".join(describe_video(lbl, a) for lbl, a, _ in videos)})
        for lbl, a, path in videos:
            for caption, p in _keyframes(path, a.scenes or [], lbl, tmpd / lbl):
                content += image_block(p, caption)
        if supports_audio(llm):
            for lbl, a, path in videos:
                mp3 = extract_audio_mp3(path, tmpd / f"{lbl}.mp3")
                if mp3 is not None:
                    content.append({"type": "text", "text": f"Áudio original de {lbl}:"})
                    content.append({"type": "audio", "path": str(mp3)})
        content.append({"type": "text", "text": (
            "Analise os dois vídeos juntos, como um editor de anúncios de performance:\n"
            "1. Eles mostram o mesmo produto? Compare formato, cor, marca e detalhes. Se forem produtos diferentes "
            "ou não tiverem relação suficiente, diga claramente (mesmo_produto=false).\n"
            "2. Liste as características reais do produto, só o que se vê ou se ouve claramente.\n"
            "3. Transcreva as falas originais e os textos na tela (servem só para garantir que a copy nova NÃO os copie).\n"
            "4. Aponte cenas repetidas entre os vídeos, cenas fracas e as melhores para o gancho.\n"
            "5. Defina a estratégia de venda e uma sequência que use o melhor de cada vídeo, com continuidade, "
            "sem mudanças bruscas de contexto e com o produto como protagonista.")})
        system = PRINCIPIOS + "\nTarefa: analisar dois vídeos de produto em conjunto para montar um único anúncio."
        return llm.structured(system, content, CombinedAnalysis, effort="high")


def facts_from(analysis: CombinedAnalysis, notes: str = "") -> list[dict]:
    """Características reais viram os 'fatos' do produto: as únicas afirmações que a copy pode fazer."""
    facts = []
    for i, c in enumerate(analysis.caracteristicas):
        src = analysis.origem_caracteristicas[i] if i < len(analysis.origem_caracteristicas) else "vídeos enviados"
        if c.strip():
            facts.append({"text": c.strip(), "source": src})
    if notes.strip():
        facts.append({"text": notes.strip(), "source": "informado pelo anunciante"})
    return facts
