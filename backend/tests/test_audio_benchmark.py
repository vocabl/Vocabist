"""tools/audio_benchmark.py against a fake speech service (mocked; not a live result)."""
import asyncio
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.dirname(HERE)
sys.path.insert(0, BACKEND)
sys.path.insert(0, os.path.join(BACKEND, "tools"))

import audio_benchmark as ab  # noqa: E402
from ai.audio import pcm16_to_wav  # noqa: E402


def fake(accept=lambda v: "EN-US" in v):
    calls = []

    async def synth(text, voice, lang):
        calls.append((text, voice, lang))
        if not accept(voice):
            e = RuntimeError("bad voice")
            e.code = "bad_request"
            raise e
        return {"audio": pcm16_to_wav(b"\x10\x27" * 22050, 22050)}       # one second

    async def voices():
        calls.append(("list",))
        return {"en-US": ["Magpie-Multilingual.EN-US.Sofia", "Magpie-Multilingual.EN-US.Ray"]}
    return synth, voices, calls


def test_hard_cap_and_order(tmp_path):
    synth, voices, calls = fake()
    rep = asyncio.run(ab.run(synth, voices, 5, str(tmp_path)))
    assert rep["calls_used"] == 5 == len(calls) and calls[0] == ("list",)
    assert rep["stopped_at_cap"] is True and len(rep["clips"]) == 4 and rep["probes"] == []
    assert len([f for f in os.listdir(tmp_path) if f.endswith(".wav")]) == 4
    # the cap never exceeds the hard maximum, whatever is asked
    synth, voices, calls = fake()
    rep = asyncio.run(ab.run(synth, voices, 500))
    assert rep["max_calls"] == ab.HARD_MAX_CALLS and len(calls) <= ab.HARD_MAX_CALLS


def test_sample_covers_every_focus_and_genre_within_one_clip():
    s = ab.sample_texts()
    import content_v2 as cv
    assert {x["group"] for x in s if x["kind"] == "drill"} == set(cv.FOCUS)
    assert {x["group"] for x in s if x["kind"] == "listening"} == set(cv.GENRES)
    assert all(0 < len(x["text"]) <= cv.TTS_MAX_CHARS for x in s)
    assert s == ab.sample_texts()                                            # deterministic


def test_probes_report_acceptance_without_claiming_an_accent():
    synth, voices, _ = fake()
    rep = asyncio.run(ab.run(synth, voices, 40))
    probes = {p["voice"]: p for p in rep["probes"]}
    assert probes["Magpie-Multilingual.EN-US.Ray"]["accepted"] is True
    assert probes["Magpie-Multilingual.EN-GB.Sofia"]["accepted"] is False
    assert probes["Magpie-Multilingual.EN-GB.Sofia"]["error"] == "bad_request"
    assert all(p["accent_verified"] is False for p in rep["probes"])
    s = rep["summary"]
    assert s["succeeded"] == s["clips"] == len(ab.sample_texts()) and s["latency_ms_median"] >= 0
    assert s["projection_all_content"]["clips"] == s["content"]["drill_clips"] + s["content"]["listening_clips"]
    md = ab.markdown(rep)
    assert "not a verified accent" in md and "No price" in md
    assert "English locale voices: Magpie-Multilingual.EN-US.Ray, Magpie-Multilingual.EN-US.Sofia" in md


def test_failures_are_counted_and_nothing_runs_without_a_key(monkeypatch, capsys):
    synth, voices, _ = fake(accept=lambda v: False)
    rep = asyncio.run(ab.run(synth, None, 3))
    assert rep["summary"]["succeeded"] == 0 and rep["summary"]["errors"] == ["bad_request"]
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    assert ab.main(["--max-calls", "3"]) == 0
    assert "nothing was called" in capsys.readouterr().out
