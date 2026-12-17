"""Monta a lista de cenas (qual trecho de vídeo cobre cada fala).

Regras de edição orientada à conversão:
- Cortes acompanham a fala: um novo trecho começa junto com uma nova frase.
- Estilo "natural" segura planos mais longos; "dinamico" corta mais, sem passar do limite.
- O mesmo trecho não se repete enquanto houver material novo.
- Dicas de cena da fala (ex.: "dobrando") têm prioridade quando batem com a descrição da cena.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

from ..models import Asset
from ..script import Script
from ..voice.narration import Narration

MAX_SHOT = {"natural": 5.0, "dinamico": 2.6}
MIN_SHOT = 0.9
EDGE_TRIM = 0.15  # evita pegar o quadro exato do corte original


@dataclass
class Segment:
    asset_id: str
    src_in: float
    src_out: float
    start: float
    end: float

    @property
    def duration(self) -> float:
        return self.end - self.start


@dataclass
class EditSpec:
    duration: float
    segments: list[Segment]

    def as_dict(self) -> dict:
        return {"duration": round(self.duration, 3), "segments": [asdict(s) for s in self.segments]}


class PlanningError(Exception):
    pass


@dataclass
class _Shot:
    asset_id: str
    start: float
    end: float
    text: str
    used: float = 0.0  # quanto do trecho já foi usado

    @property
    def remaining(self) -> float:
        return self.end - self.start - self.used


def _shots(assets: list[Asset]) -> list[_Shot]:
    shots = []
    for a in assets:
        scenes = a.scenes or [{"start": 0.0, "end": a.duration or 0.0}]
        for sc in scenes:
            s, e = float(sc["start"]) + EDGE_TRIM, float(sc["end"]) - EDGE_TRIM
            if e - s >= MIN_SHOT:
                text = (sc.get("description", "") + " " + " ".join(sc.get("tags", []))).lower()
                shots.append(_Shot(a.id, s, e, text))
    return shots


def _interleave(shots: list[_Shot]) -> list[_Shot]:
    """Alterna entre materiais diferentes para dar variedade sem embaralhar ao acaso."""
    by_asset: dict[str, list[_Shot]] = {}
    for s in shots:
        by_asset.setdefault(s.asset_id, []).append(s)
    out, queues = [], list(by_asset.values())
    while any(queues):
        for q in queues:
            if q:
                out.append(q.pop(0))
    return out


def plan_edit(script: Script, narration: Narration, assets: dict[str, Asset], edit_style: str = "natural") -> EditSpec:
    if not assets:
        raise PlanningError("nenhum material autorizado para montar o vídeo")
    max_shot = MAX_SHOT.get(edit_style, MAX_SHOT["natural"])
    pool = _interleave(_shots(list(assets.values())))
    if not pool:
        raise PlanningError("os materiais não têm trechos utilizáveis")

    # Janela de cada fala: do início dela até o início da próxima (a primeira começa em 0).
    windows = []
    for i, lt in enumerate(narration.lines):
        start = 0.0 if i == 0 else lt.start
        end = narration.lines[i + 1].start if i + 1 < len(narration.lines) else narration.duration
        windows.append((start, end))

    segments: list[Segment] = []
    cursor = 0
    for (w_start, w_end), line in zip(windows, script.lines):
        t = w_start
        # trecho fixado manualmente
        if line.asset_id:
            if line.asset_id not in assets:
                raise PlanningError(f"a fala '{line.text[:30]}...' usa um material sem autorização")
            a = assets[line.asset_id]
            src_in = line.source_in or 0.0
            src_out = line.source_out or min((a.duration or 0), src_in + (w_end - w_start))
            avail = src_out - src_in
            take = min(avail, w_end - w_start)
            segments.append(Segment(a.id, src_in, src_in + take, t, t + take))
            t += take
        hint = line.scene_hint.lower().strip()
        while w_end - t > 0.05:
            need = w_end - t
            shot = None
            if hint:
                shot = next((s for s in pool if hint in s.text and s.remaining >= MIN_SHOT), None)
            if shot is None:
                for _ in range(len(pool)):
                    cand = pool[cursor % len(pool)]
                    cursor += 1
                    if cand.remaining >= MIN_SHOT:
                        shot = cand
                        break
            if shot is None:  # material acabou: reaproveita do início
                for s in pool:
                    s.used = 0.0
                shot = pool[cursor % len(pool)]
                cursor += 1
            take = min(need, shot.remaining, max_shot)
            # não deixa sobrar um pedacinho curto demais no fim da fala
            leftover = need - take
            if 0 < leftover < MIN_SHOT:
                if shot.remaining >= need and need <= max_shot + MIN_SHOT:
                    take = need                      # estica um pouco este plano
                elif take - (MIN_SHOT - leftover) >= MIN_SHOT:
                    take -= MIN_SHOT - leftover      # encurta para o próximo ter duração mínima
            src_in = shot.start + shot.used
            segments.append(Segment(shot.asset_id, round(src_in, 3), round(src_in + take, 3), round(t, 3), round(t + take, 3)))
            shot.used += take
            t += take
    # funde trechos contínuos do mesmo plano (fala nova sem corte quando o plano continua)
    merged: list[Segment] = []
    for s in segments:
        p = merged[-1] if merged else None
        if p and p.asset_id == s.asset_id and abs(p.src_out - s.src_in) < 0.02 and p.duration + s.duration <= max_shot:
            p.src_out, p.end = s.src_out, s.end
        else:
            merged.append(s)
    return EditSpec(narration.duration, merged)
