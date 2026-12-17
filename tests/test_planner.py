from types import SimpleNamespace

from criativo.edit.planner import plan_edit
from criativo.script import Script
from criativo.voice.narration import LineTiming, Narration


def asset(id_, scenes):
    return SimpleNamespace(id=id_, duration=scenes[-1][1], scenes=[{"start": a, "end": b} for a, b in scenes])


def narration(n_lines=5, line=3.0, gap=0.3):
    lines, t = [], 0.2
    for i in range(n_lines):
        lines.append(LineTiming(i, f"frase {i}", t, t + line))
        t += line + gap
    return Narration(path=None, duration=t + 0.3, lines=lines)


def test_usa_um_video_e_mantem_a_ordem_original():
    a = asset("a", [(0, 8), (8, 20), (20, 30), (30, 45)])
    b = asset("b", [(0, 10), (10, 20)])
    nar = narration()
    script = Script(lines=[{"text": l.text} for l in nar.lines])
    spec = plan_edit(script, nar, {"a": a, "b": b})
    assert spec.source_ids == ["a"]
    assert {s.asset_id for s in spec.segments} == {"a"}
    ins = [s.src_in for s in spec.segments]
    assert ins == sorted(ins)  # nunca volta no vídeo original
    # cobre a narração inteira sem buracos
    assert spec.segments[0].start == 0
    for x, y in zip(spec.segments, spec.segments[1:]):
        assert abs(x.end - y.start) < 1e-6
    assert abs(spec.segments[-1].end - nar.duration) < 1e-3
    # começo da narração usa o começo do vídeo e o fim usa o fim
    assert spec.segments[0].src_in < 5 and spec.segments[-1].src_out > 35


def test_segundo_video_so_quando_falta_material():
    a = asset("a", [(0, 6), (6, 12)])
    b = asset("b", [(0, 10), (10, 25)])
    nar = narration()
    script = Script(lines=[{"text": l.text} for l in nar.lines])
    spec = plan_edit(script, nar, {"a": a, "b": b}, max_sources=2)
    assert spec.source_ids[0] == "b" and len(spec.source_ids) <= 2


def test_dica_de_cena_leva_a_fala_para_a_imagem_certa():
    import numpy as np

    from criativo.media.vision import FrameIndex

    a = asset("a", [(0, 40)])
    times = np.arange(0.25, 40, 0.5)
    # quadros entre 25s e 30s "mostram a esteira dobrando" (vetor [0, 1]); o resto, outra coisa ([1, 0])
    embs = np.array([[0.0, 1.0] if 25 <= t < 30 else [1.0, 0.0] for t in times], dtype=np.float32)
    nar = narration(n_lines=3)
    script = Script(lines=[{"text": "a"}, {"text": "b", "scene_hint": "dobrando"}, {"text": "c"}])
    spec = plan_edit(script, nar, {"a": a}, visual={"a": FrameIndex(times, embs)},
                     hint_embs={1: np.array([0.0, 1.0], dtype=np.float32)})
    seg = next(s for s in spec.segments if abs(s.start - nar.lines[1].start) < 1e-3)
    assert 24.5 <= seg.src_in <= 28


def test_trecho_fixado_e_respeitado():
    a = asset("a", [(0, 40)])
    nar = narration(n_lines=3)
    script = Script(lines=[{"text": "a"}, {"text": "b", "asset_id": "a", "source_in": 20.0}, {"text": "c"}])
    spec = plan_edit(script, nar, {"a": a})
    seg = next(s for s in spec.segments if abs(s.start - nar.lines[1].start) < 1e-3)
    assert abs(seg.src_in - 20.0) < 0.3


def test_cena_indicada_pela_analise_e_respeitada():
    a = asset("a", [(0, 40)])
    nar = narration(n_lines=3)
    script = Script(lines=[{"text": "a"}, {"text": "b", "asset_id": "a", "source_in": 22.0, "source_out": 27.0},
                           {"text": "c"}])
    spec = plan_edit(script, nar, {"a": a})
    seg = next(s for s in spec.segments if abs(s.start - nar.lines[1].start) < 1e-3)
    assert 22.0 - 0.01 <= seg.src_in <= 24.5
