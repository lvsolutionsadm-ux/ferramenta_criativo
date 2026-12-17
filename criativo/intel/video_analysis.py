"""Análise visual dos vídeos com o Claude: divide o vídeo em cenas e descreve o que cada uma mostra.

O copywriter usa essas cenas para escrever as falas na ordem do vídeo, e o editor
usa os tempos para que cada fala apareça junto com a imagem que ela descreve.
"""
from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from pydantic import BaseModel, Field

from .llm import LLM, get_llm, image_block
from .principles import PRINCIPIOS

MAX_FRAMES = 60


class SceneInfo(BaseModel):
    start: float
    end: float
    acao: str = Field(description="o que acontece, em poucas palavras (ex.: 'dobra a barra da esteira')")
    descricao: str = Field(description="descrição visual objetiva")
    mostra_produto: bool
    qualidade: int = Field(description="1 a 5: nitidez, enquadramento, clareza da demonstração")
    texto_na_tela: bool = Field(description="há texto/legenda queimado na imagem")
    pessoa_falando: bool = Field(description="alguém fala para a câmera (boca em movimento em primeiro plano)")
    usos: list[str] = Field(description="para que serve: gancho, demonstracao, beneficio, detalhe, cta")
    posicao_produto: str = Field(description="onde o produto fica na tela: topo, meio, baixo ou tela_toda")


class VideoAnalysis(BaseModel):
    produto_identificado: str = Field(description="produto, marca e modelo visíveis")
    resumo: str
    sequencia: str = Field(description="a ordem natural da demonstração neste vídeo")
    cenas: list[SceneInfo]
    problemas: list[str] = Field(description="o que pode atrapalhar (texto queimado, marca diferente, tremido...)")


def sample_frames(video: Path, duration: float, out_dir: Path) -> list[tuple[float, Path]]:
    step = max(1.0, duration / MAX_FRAMES)
    out_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(video), "-vf", f"fps=1/{step},scale=360:-2",
                    "-q:v", "5", str(out_dir / "f%04d.jpg")], check=True)
    return [((i + 0.5) * step, p) for i, p in enumerate(sorted(out_dir.glob("f*.jpg")))]


def analyze_video(video: Path, duration: float, product_name: str, llm: LLM | None = None) -> VideoAnalysis:
    llm = llm or get_llm()
    with tempfile.TemporaryDirectory() as tmp:
        frames = sample_frames(video, duration, Path(tmp))
        content: list[dict] = [{"type": "text", "text": (
            f"Quadros de um vídeo de {duration:.1f}s do produto '{product_name}', em ordem, com o tempo de cada um.")}]
        for t, p in frames:
            content += image_block(p, f"t={t:.1f}s")
        content.append({"type": "text", "text": (
            "Divida o vídeo em cenas contínuas (cada cena = uma ação), cobrindo do início ao fim, com tempos em "
            "segundos coerentes com os quadros. Descreva só o que se vê; não suponha funcionalidades. "
            "Aponte se aparecem produtos ou marcas diferentes, texto queimado na imagem ou pessoas falando para a câmera.")})
        system = PRINCIPIOS + "\nTarefa: analisar visualmente um vídeo de produto para edição de um criativo."
        # os quadros são lidos durante a chamada, então ela precisa acontecer antes de apagar a pasta
        result = llm.structured(system, content, VideoAnalysis, effort="medium")
    result.cenas = _clean(result.cenas, duration)
    return result


def _clean(scenes: list[SceneInfo], duration: float) -> list[SceneInfo]:
    out = []
    for s in sorted(scenes, key=lambda s: s.start):
        s.start = max(0.0, min(s.start, duration))
        s.end = max(s.start, min(s.end, duration))
        if out and s.start < out[-1].end:
            s.start = out[-1].end
        if s.end - s.start >= 0.5:
            out.append(s)
    return out


def scenes_for_asset(analysis: VideoAnalysis) -> list[dict]:
    """Converte para o formato de cenas do material (usado pelo planejador)."""
    return [{"start": s.start, "end": s.end, "description": f"{s.acao}. {s.descricao}",
             "tags": s.usos + (["texto_na_tela"] if s.texto_na_tela else []) + (["fala"] if s.pessoa_falando else []),
             "quality": s.qualidade, "shows_product": s.mostra_produto, "product_position": s.posicao_produto}
            for s in analysis.cenas]
