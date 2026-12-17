"""Monta a lista de cenas (qual trecho de vídeo cobre cada fala).

Regras de edição orientada à conversão:
- Por padrão o criativo usa UM vídeo de origem. Um segundo só entra se o primeiro não tiver
  material suficiente, e nunca mais de dois. Misturar vários vídeos sem relação confunde quem assiste.
- A ordem do vídeo original é respeitada (abrir -> usar -> dobrar e guardar). O vídeo de origem
  já conta uma história; a edição só enxuga, acompanhando a narração.
- Cada fala começa num ponto do vídeo escolhido para a imagem mostrar o que está sendo dito
  (análise visual com CLIP sobre a dica de cena da fala). Sem dica, segue a ordem natural.
- O corte acontece junto com a troca de frase; dentro da frase o plano continua.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np

from ..models import Asset
from ..script import Script
from ..voice.narration import Narration

MIN_SHOT = 1.2
EDGE_TRIM = 0.15  # evita pegar o quadro exato do corte original
MAX_SOURCES = 2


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
    source_ids: list[str]

    def as_dict(self) -> dict:
        return {"duration": round(self.duration, 3), "source_ids": self.source_ids,
                "segments": [asdict(s) for s in self.segments]}


class PlanningError(Exception):
    pass


@dataclass
class _Shot:
    asset_id: str
    start: float
    end: float
    text: str

    @property
    def length(self) -> float:
        return self.end - self.start


def _shots(asset: Asset) -> list[_Shot]:
    scenes = asset.scenes or [{"start": 0.0, "end": asset.duration or 0.0}]
    out = []
    for sc in scenes:
        s, e = float(sc["start"]) + EDGE_TRIM, float(sc["end"]) - EDGE_TRIM
        if e - s >= MIN_SHOT:
            out.append(_Shot(asset.id, s, e, (sc.get("description", "") + " " + " ".join(sc.get("tags", []))).lower()))
    return out


def _scene_shot(asset: Asset, idx: int, pinned: bool = False) -> _Shot | None:
    scenes = asset.scenes or []
    if not 0 <= idx < len(scenes):
        return None
    sc = scenes[idx]
    a, b = float(sc["start"]), float(sc["end"])
    trim = EDGE_TRIM if b - a > 2 * EDGE_TRIM + MIN_SHOT else 0.0
    s, e = a + trim, b - trim
    if e - s < (0.4 if pinned else MIN_SHOT):
        return None
    return _Shot(asset.id, s, e, (sc.get("description", "") + " " + " ".join(sc.get("tags", []))).lower())


def sequence_timeline(assets: dict[str, Asset], sequence: list[tuple[str, int]], needed: float,
                      avoid: set[tuple[str, int]] | None = None) -> list[_Shot]:
    """Linha do tempo na ordem decidida pelo roteiro (cenas intercaladas de vários vídeos).

    Cada cena usada aparece uma vez, na ordem da primeira fala que a usa. Logo depois dela entram as cenas
    seguintes do mesmo vídeo (a continuação natural da ação) como folga, para que uma fala mais longa que
    a sua cena continue no mesmo plano em vez de pular para outro assunto.
    """
    avoid = avoid or set()
    order: list[tuple[str, int]] = []
    for key in sequence:
        if key not in order and key[0] in assets:
            order.append(key)
    used = set(order)
    for depth in range(1, 40):
        timeline: list[_Shot] = []
        taken: set[tuple[str, int]] = set()
        for aid, idx in order:
            shot = _scene_shot(assets[aid], idx, pinned=True)
            if shot is None or (aid, idx) in taken:
                continue
            timeline.append(shot)
            taken.add((aid, idx))
            for k in range(1, depth + 1):
                nxt = (aid, idx + k)
                if nxt in used or nxt in taken or nxt in avoid:
                    break
                extra = _scene_shot(assets[aid], idx + k)
                if extra is None:
                    if idx + k >= len(assets[aid].scenes or []):
                        break
                    continue
                timeline.append(extra)
                taken.add(nxt)
        total = sum(s.length for s in timeline)
        if total >= needed * 1.15:
            return timeline
    # ainda falta material: entram as demais cenas dos vídeos (primeiro as boas, depois as evitadas)
    for allow_avoided in (False, True):
        for aid, asset in assets.items():
            for i in range(len(asset.scenes or [])):
                if total >= needed * 1.05:
                    return timeline
                if (aid, i) in taken or ((aid, i) in avoid and not allow_avoided):
                    continue
                extra = _scene_shot(asset, i, pinned=True)
                if extra is not None:
                    timeline.append(extra)
                    taken.add((aid, i))
                    total += extra.length
    if total < needed:
        raise PlanningError(
            f"material insuficiente: o texto precisa de {needed:.0f}s e os dois vídeos têm {total:.0f}s úteis")
    return timeline


def choose_sources(assets: list[Asset], needed: float, max_sources: int = 1) -> list[Asset]:
    """Escolhe o vídeo com mais material útil; adiciona um segundo só se faltar material."""
    ranked = sorted(assets, key=lambda a: sum(s.length for s in _shots(a)), reverse=True)
    chosen, total = [], 0.0
    for a in ranked:
        usable = sum(s.length for s in _shots(a))
        if usable <= 0:
            continue
        chosen.append(a)
        total += usable
        # pede folga de 30% para a edição poder pular trechos fracos
        if total >= needed * 1.3 or len(chosen) >= min(max_sources, MAX_SOURCES):
            break
    if not chosen:
        raise PlanningError("os materiais não têm trechos utilizáveis")
    if total < needed:
        raise PlanningError(
            f"material insuficiente: a narração tem {needed:.0f}s e os vídeos escolhidos têm {total:.0f}s úteis")
    return chosen


GRID = 0.25  # resolução das posições no material (segundos)
# Estilo "dinamico": frases longas ganham um corte seco no meio, pulando um pedaço do plano.
JUMP_MIN_LINE = 3.5
JUMP_SKIP = 1.0


def _to_source(timeline: list[_Shot], pos: float) -> tuple[int, float]:
    acc = 0.0
    for i, s in enumerate(timeline):
        if pos < acc + s.length - 1e-9:
            return i, s.start + (pos - acc)
        acc += s.length
    return len(timeline) - 1, timeline[-1].end


def _to_timeline(timeline: list[_Shot], asset_id: str, t: float) -> float | None:
    acc = 0.0
    for s in timeline:
        if s.asset_id == asset_id and s.start - 0.3 <= t < s.end:
            return acc + max(0.0, t - s.start)
        acc += s.length
    return None


def _visual_scores(timeline, positions, dur, hint_emb, visual) -> np.ndarray:
    """Para cada posição inicial, quanto os primeiros segundos do trecho combinam com a dica de cena."""
    look = min(dur, 3.0)
    z = {}
    for aid, fi in visual.items():
        sc = fi.scores(hint_emb)
        z[aid] = (sc - sc.mean()) / (sc.std() + 1e-6)  # normaliza por vídeo
    out = np.zeros(len(positions), dtype=np.float32)
    for k, pos in enumerate(positions):
        idx, t = _to_source(timeline, pos)
        aid = timeline[idx].asset_id
        fi = visual.get(aid)
        if fi is None or len(fi.times) == 0:
            continue
        m = (fi.times >= t) & (fi.times < t + look)
        if m.any():
            out[k] = float(z[aid][m].mean())
    return out


def _align(durs: list[float], L: float, scores: list[np.ndarray | None]) -> list[float]:
    """Escolhe o início de cada fala no material, em ordem e sem repetir trechos,
    maximizando o quanto a imagem combina com o que está sendo dito (programação dinâmica)."""
    K = int(L / GRID) + 1
    n = len(durs)
    need = [int(np.ceil(d / GRID)) for d in durs]
    NEG = -1e9
    f = np.full((n, K), NEG, dtype=np.float64)
    back = np.zeros((n, K), dtype=np.int64)
    for i in range(n):
        sc = scores[i] if scores[i] is not None else np.zeros(K)
        # leve preferência pela posição proporcional, para falas sem dica seguirem a ordem natural
        prop = sum(durs[:i]) / max(sum(durs), 1e-6) * (L - sum(durs)) + sum(durs[:i])
        bias = -0.15 * np.abs(np.arange(K) * GRID - prop) / max(L, 1.0)
        for k in range(K):
            if k * GRID + durs[i] > L + 1e-6:
                break
            if i == 0:
                f[0, k] = sc[k] + bias[k]
                continue
            lim = k - need[i - 1]
            if lim < 0:
                continue
            j = int(np.argmax(f[i - 1, : lim + 1]))
            if f[i - 1, j] <= NEG / 2:
                continue
            f[i, k] = f[i - 1, j] + sc[k] + bias[k]
            back[i, k] = j
    k = int(np.argmax(f[n - 1]))
    if f[n - 1, k] <= NEG / 2:
        raise PlanningError("não foi possível encaixar as falas no material disponível")
    pos = [0] * n
    for i in range(n - 1, -1, -1):
        pos[i] = k
        k = int(back[i, k])
    return [p * GRID for p in pos]


def plan_edit(script: Script, narration: Narration, assets: dict[str, Asset], edit_style: str = "natural",
              max_sources: int = 1, visual: dict | None = None, hint_embs: dict | None = None,
              sources: list[Asset] | None = None, sequence: list[tuple[str, int]] | None = None,
              avoid: set[tuple[str, int]] | None = None) -> EditSpec:
    if not assets:
        raise PlanningError("nenhum material autorizado para montar o vídeo")
    D = narration.duration
    sources = sources or choose_sources(list(assets.values()), D, max_sources)
    if sequence:
        timeline = sequence_timeline({a.id: a for a in sources}, sequence, D, avoid)
    else:
        timeline = [s for a in sources for s in _shots(a)]
    L = sum(s.length for s in timeline)

    # Janela de cada fala: do início dela até o início da próxima (a primeira começa em 0).
    windows = []
    for i, lt in enumerate(narration.lines):
        start = 0.0 if i == 0 else lt.start
        end = narration.lines[i + 1].start if i + 1 < len(narration.lines) else D
        windows.append((start, end))
    durs = [b - a for a, b in windows]
    jump = [edit_style == "dinamico" and d > JUMP_MIN_LINE for d in durs]
    material = [d + (JUMP_SKIP if j else 0.0) for d, j in zip(durs, jump)]
    if sum(material) > L:
        jump = [False] * len(durs)
        material = durs

    positions = np.arange(int(L / GRID) + 1) * GRID
    scores: list[np.ndarray | None] = []
    for i, line in enumerate(script.lines):
        if visual and hint_embs and i in hint_embs:
            scores.append(_visual_scores(timeline, positions, material[i], hint_embs[i], visual))
        else:
            scores.append(None)
    # Falas ligadas a um trecho do material (pela análise visual ou pelo usuário):
    # - com início e fim (cena): a fala começa dentro da cena, de preferência no começo dela;
    # - só com início: a fala começa exatamente ali.
    for i, line in enumerate(script.lines):
        if not (line.asset_id and line.source_in is not None):
            continue
        a = _to_timeline(timeline, line.asset_id, line.source_in)
        if a is None:
            raise PlanningError(f"a fala {i + 1} aponta para um trecho fora do material escolhido")
        pref = np.full(len(positions), -1e6 if line.source_out is None else -3.0, dtype=np.float32)
        if line.source_out is None:
            pref[min(int(round(a / GRID)), len(positions) - 1)] = 0.0
        else:
            b = _to_timeline(timeline, line.asset_id, max(line.source_in, line.source_out - 0.3))
            b = a if b is None else b
            inside = (positions >= a - 1e-6) & (positions <= b + 1e-6)
            # dentro da cena é bom; quanto mais perto do começo da cena, melhor
            pref[inside] = 3.0 - 0.5 * (positions[inside] - a) / max(b - a, 1.0)
        scores[i] = pref if scores[i] is None else scores[i] + pref
    starts = _align(material, L, scores)

    segments: list[Segment] = []
    for (w_start, w_end), p, j in zip(windows, starts, jump):
        t, pos = w_start, p
        cut_at = w_start + (w_end - w_start) / 2 if j else None
        while w_end - t > 1e-3:
            if cut_at is not None and t >= cut_at - 1e-3:
                pos += JUMP_SKIP
                cut_at = None
            limit = (cut_at if cut_at is not None else w_end)
            idx, src_in = _to_source(timeline, pos)
            shot = timeline[idx]
            take = min(limit - t, shot.end - src_in)
            if take < 0.05:
                if idx == len(timeline) - 1:
                    # acabou o material por arredondamento: segura os últimos quadros do plano final
                    missing = limit - t
                    if missing > 1.0:
                        raise PlanningError("material insuficiente para cobrir toda a narração")
                    src_in = max(shot.start, shot.end - missing)
                    take = shot.end - src_in
                    if take < 0.05:
                        break
                else:  # fim de um plano: pula para o próximo
                    pos += shot.end - src_in + 1e-6
                    continue
            segments.append(Segment(shot.asset_id, round(src_in, 3), round(src_in + take, 3),
                                    round(t, 3), round(t + take, 3)))
            t += take
            pos += take

    merged: list[Segment] = []
    for s in segments:
        prev = merged[-1] if merged else None
        if prev and prev.asset_id == s.asset_id and abs(prev.src_out - s.src_in) < 0.02:
            prev.src_out, prev.end = s.src_out, s.end
        else:
            merged.append(s)
    return EditSpec(D, merged, [a.id for a in sources])
