from criativo.edit.overlays import chunk_captions
from criativo.edit.style import DEFAULT_STYLE
from criativo.voice.narration import LineTiming, word_timings


def test_blocos_curtos_e_continuos():
    text = "Essa é a esteira dobrável que cabe em qualquer canto da casa."
    line = LineTiming(0, text, 0.2, 3.4, word_timings(text, 0.2, 3.4))
    chunks = chunk_captions([line], DEFAULT_STYLE)
    assert len(chunks) >= 3
    assert all(len(c.text) <= DEFAULT_STYLE.caption_max_chars + 8 for c in chunks)
    assert " ".join(c.text for c in chunks) == text
    for a, b in zip(chunks, chunks[1:]):
        assert a.end == b.start  # sem piscar entre blocos
    assert abs(chunks[-1].end - 3.4) < 1e-6
