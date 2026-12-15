"""Small text-to-speech benchmark for Track B content (manual; a hard cap on calls).

    NVIDIA_API_KEY=... python tools/audio_benchmark.py --max-calls 30 --out-dir /tmp/audio-bench

What it does, in this order, stopping at --max-calls (hard maximum 40):
  1. asks the Magpie TTS endpoint which voices it serves (one call; recorded, not assumed);
  2. synthesizes a fixed sample with the production voice (TTS_VOICE, default
     Magpie-Multilingual.EN-US.Sofia): one drill per focus and the first turn of one listening
     exercise per genre, taken from content_library/v2 in a fixed order;
  3. tries one short sentence with each candidate voice (other EN-US speakers, plus names an
     en-GB or Indian English voice would have) and reports whether the service accepted it.
     An accepted voice is NOT a verified accent: a person has to listen before the app may
     label any audio as British or Indian English.

Measured: latency, audio length, bytes, success or the error code. From the sample it projects
the clip count, storage and time for generating all content audio. No price is calculated:
NVIDIA publishes no per-request price for the hosted Magpie endpoint used here.

Never touches the database or the TTS cache, never prints the key, and writes WAV files only to
--out-dir (for a person to listen to). Without NVIDIA_API_KEY nothing is called.
"""
from __future__ import annotations

import argparse
import asyncio
import io
import json
import os
import statistics
import sys
import time
import wave
from typing import Any, Callable, Dict, List, Optional

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.dirname(HERE)
sys.path.insert(0, BACKEND)

HARD_MAX_CALLS = 40
DEFAULT_VOICE = "Magpie-Multilingual.EN-US.Sofia"
PROBE_TEXT = "Could you tell me the way to the station, please?"
# Other EN-US speakers from NVIDIA's voice naming guide, then names an en-GB or Indian English voice
# would carry. The service decides; nothing here is assumed to exist.
CANDIDATE_VOICES = [
    ("Magpie-Multilingual.EN-US.Ray", "en-US"),
    ("Magpie-Multilingual.EN-US.Aria", "en-US"),
    ("Magpie-Multilingual.EN-US.Jason", "en-US"),
    ("Magpie-Multilingual.EN-US.Leo", "en-US"),
    ("Magpie-Multilingual.EN-US.Mia", "en-US"),
    ("Magpie-Multilingual.EN-GB.Sofia", "en-GB"),
    ("Magpie-Multilingual.EN-GB.Ray", "en-GB"),
    ("Magpie-Multilingual.EN-IN.Sofia", "en-IN"),
]


def sample_texts() -> List[Dict[str, str]]:
    """One drill per focus and one listening first turn per genre, fixed order, at most 300 characters."""
    import content_v2 as cv
    from content_pipeline import dataset
    out: List[Dict[str, str]] = []
    seen = set()
    for r in sorted(dataset.records("listen_repeat"), key=lambda r: r["id"]):
        if r["focus"] not in seen:
            seen.add(r["focus"])
            out.append({"kind": "drill", "group": r["focus"], "id": r["id"], "text": cv.drill_parts(r)[0]})
    seen = set()
    for r in sorted(dataset.records("listening"), key=lambda r: r["id"]):
        if r["genre"] not in seen and r.get("transcript"):
            seen.add(r["genre"])
            out.append({"kind": "listening", "group": r["genre"], "id": r["id"],
                        "text": cv.tts_chunks(r["transcript"][0]["text"])[0]})
    return out


def content_totals() -> Dict[str, int]:
    """Every clip the app could request: drill parts and listening turn chunks."""
    import content_v2 as cv
    from content_pipeline import dataset
    drill = [p for r in dataset.records("listen_repeat") for p in cv.drill_parts(r)]
    turns = [c for r in dataset.records("listening") for t in r.get("transcript") or [] for c in cv.tts_chunks(t["text"])]
    return {"drill_clips": len(drill), "drill_chars": sum(map(len, drill)),
            "listening_clips": len(turns), "listening_chars": sum(map(len, turns))}


def wav_seconds(data: bytes) -> Optional[float]:
    try:
        with wave.open(io.BytesIO(data)) as w:
            return round(w.getnframes() / float(w.getframerate()), 3)
    except Exception:
        return None


class Budget:
    def __init__(self, max_calls: int):
        self.max = max(0, min(HARD_MAX_CALLS, int(max_calls)))
        self.used = 0

    def take(self) -> bool:
        if self.used >= self.max:
            return False
        self.used += 1
        return True


def _err(e: Exception) -> str:
    return str(getattr(e, "code", "") or type(e).__name__)


async def run(synth: Callable[..., Any], list_voices: Optional[Callable[[], Any]], max_calls: int,
              out_dir: Optional[str] = None, voice: str = DEFAULT_VOICE) -> Dict[str, Any]:
    """synth(text, voice, language_code) -> {"audio": bytes}; list_voices() -> {lang: [names]}."""
    budget = Budget(max_calls)
    report: Dict[str, Any] = {"voice": voice, "max_calls": budget.max, "voices_served": None, "clips": [], "probes": []}
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)

    if list_voices and budget.take():
        try:
            report["voices_served"] = await list_voices()
        except Exception as e:
            report["voices_served"] = {"error": _err(e)}

    async def one(text: str, v: str, lang: str) -> Dict[str, Any]:
        t0 = time.monotonic()
        try:
            out = await synth(text, v, lang)
            data = out.get("audio") or b""
            secs = wav_seconds(data)
            return {"ok": bool(data) and secs is not None and secs > 0, "latency_ms": int((time.monotonic() - t0) * 1000),
                    "bytes": len(data), "audio_s": secs, "_audio": data}
        except Exception as e:
            return {"ok": False, "latency_ms": int((time.monotonic() - t0) * 1000), "error": _err(e)}

    for i, s in enumerate(sample_texts()):
        if not budget.take():
            report["stopped_at_cap"] = True
            break
        r = await one(s["text"], voice, "en-US")
        audio = r.pop("_audio", None)
        if out_dir and audio:
            with open(os.path.join(out_dir, f"{i:02d}-{s['kind']}-{s['group']}.wav"), "wb") as f:
                f.write(audio)
        report["clips"].append({**{k: s[k] for k in ("kind", "group", "id")}, "chars": len(s["text"]), **r})

    for v, lang in CANDIDATE_VOICES:
        if not budget.take():
            report["stopped_at_cap"] = True
            break
        r = await one(PROBE_TEXT, v, lang)
        audio = r.pop("_audio", None)
        if out_dir and audio:
            with open(os.path.join(out_dir, f"probe-{v.split('.', 1)[-1]}.wav"), "wb") as f:
                f.write(audio)
        report["probes"].append({"voice": v, "language_code": lang, "accepted": r["ok"], **r,
                                 "accent_verified": False})
    report["calls_used"] = budget.used
    report["summary"] = summarize(report["clips"], content_totals())
    return report


def summarize(clips: List[Dict[str, Any]], totals: Dict[str, int]) -> Dict[str, Any]:
    ok = [c for c in clips if c.get("ok")]
    lat = sorted(c["latency_ms"] for c in ok)
    out: Dict[str, Any] = {"clips": len(clips), "succeeded": len(ok), "failed": len(clips) - len(ok),
                           "errors": sorted({c.get("error") for c in clips if c.get("error")}), "content": totals}
    if not ok:
        return out
    chars = sum(c["chars"] for c in ok)
    secs = sum(c["audio_s"] or 0 for c in ok)
    byts = sum(c["bytes"] for c in ok)
    all_chars = totals["drill_chars"] + totals["listening_chars"]
    all_clips = totals["drill_clips"] + totals["listening_clips"]
    p95 = lat[min(len(lat) - 1, int(round(0.95 * (len(lat) - 1))))]
    out.update({
        "latency_ms_median": int(statistics.median(lat)), "latency_ms_p95": p95, "latency_ms_max": lat[-1],
        "audio_seconds_per_char": round(secs / chars, 4), "bytes_per_audio_second": int(byts / secs) if secs else None,
        "realtime_factor": round(sum(lat) / 1000 / secs, 3) if secs else None,
        "projection_all_content": {
            "clips": all_clips, "characters": all_chars,
            "audio_hours": round(all_chars * secs / chars / 3600, 1),
            "storage_gb_wav": round(all_chars * byts / chars / 1e9, 2),
            "sequential_hours_at_median_latency": round(all_clips * statistics.median(lat) / 1000 / 3600, 1),
            "note": "Estimate from this sample only. Audio is generated on demand and cached per text, so only "
                    "played clips are ever generated. No price: NVIDIA publishes none for this hosted endpoint.",
        },
    })
    return out


def markdown(rep: Dict[str, Any]) -> str:
    s = rep["summary"]
    L = ["# Track B audio benchmark", "", f"Voice: `{rep['voice']}`. Calls used: {rep['calls_used']} of {rep['max_calls']}.", "",
         f"Clips: {s['succeeded']} of {s['clips']} succeeded" + (f"; errors: {', '.join(s['errors'])}" if s["errors"] else "") + "."]
    if s.get("latency_ms_median") is not None:
        p = s["projection_all_content"]
        L += [f"Latency: median {s['latency_ms_median']} ms, p95 {s['latency_ms_p95']} ms, max {s['latency_ms_max']} ms. "
              f"Real-time factor {s['realtime_factor']} (generation time / audio length).",
              f"Audio: {s['audio_seconds_per_char']} s per character; {s['bytes_per_audio_second']} bytes per second (WAV).", "",
              f"All content ({p['clips']} clips, {p['characters']} characters) would be about {p['audio_hours']} hours of audio, "
              f"{p['storage_gb_wav']} GB as WAV, and {p['sequential_hours_at_median_latency']} hours to generate one at a time. "
              + p["note"]]
    L += ["", "| Voice | Language | Accepted | Latency ms | Error |", "|---|---|---|---|---|"]
    for v in rep["probes"]:
        L.append(f"| {v['voice']} | {v['language_code']} | {'yes' if v['accepted'] else 'no'} | {v['latency_ms']} | {v.get('error', '')} |")
    L += ["", "An accepted voice name is not a verified accent. Only EN-US voices may be labelled until a person has listened."]
    if isinstance(rep.get("voices_served"), dict) and "error" not in rep["voices_served"]:
        # one model reports all its locales under one language list, so pick English voices by name
        names = sorted({n for ns in rep["voices_served"].values() for n in ns})
        english = [n for n in names if ".EN-" in n.upper()]
        L += ["", f"Voices the endpoint reports: {len(names)} in total; English locale voices: "
              + (", ".join(english) if english else "none")]
    return "\n".join(L) + "\n"


# ------------------------------------------------------------------ the live NVIDIA calls
def live_clients():
    from ai import registry
    from ai.providers import get_provider
    from ai.providers import nvidia as nv
    spec = registry.get_model("magpie-tts")
    provider = get_provider(spec.provider)

    async def synth(text: str, voice: str, lang: str):
        return await provider.speech(spec, text, voice=voice, language_code=lang)

    async def list_voices():
        def call():
            rc, auth, svc = nv._tts_service(spec.model_id)
            resp = svc.stub.GetRivaSynthesisConfig(rc.proto.riva_tts_pb2.RivaSynthesisConfigRequest(),
                                                   metadata=auth.get_auth_metadata(), timeout=spec.timeout_s)
            out: Dict[str, List[str]] = {}
            for m in resp.model_config:
                p = dict(m.parameters)
                lang = p.get("language_code", "?")
                for name in (p.get("voice_name") or "").split(","):
                    if name.strip():
                        out.setdefault(lang, []).append(name.strip())
                for name in (p.get("subvoices") or "").split(","):
                    n = name.split(":")[0].strip()
                    if n:
                        out.setdefault(lang, []).append(f"{p.get('voice_name', '').split(',')[0]}.{n}")
            return {k: sorted(set(v)) for k, v in out.items()}
        return await asyncio.to_thread(call)

    return synth, list_voices


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--max-calls", type=int, default=30)
    ap.add_argument("--out-dir", default=None, help="write the WAV clips and report.json / report.md here")
    ap.add_argument("--voice", default=os.environ.get("TTS_VOICE", DEFAULT_VOICE))
    a = ap.parse_args(argv)
    if not os.environ.get("NVIDIA_API_KEY"):
        print("NVIDIA_API_KEY is not set: nothing was called (no live results).")
        return 0
    synth, list_voices = live_clients()
    rep = asyncio.run(run(synth, list_voices, a.max_calls, a.out_dir, a.voice))
    text = json.dumps(rep, indent=2, sort_keys=True)
    if os.environ.get("NVIDIA_API_KEY", "x") in text:          # never write the key anywhere
        raise SystemExit("refusing to write a report that contains the API key")
    if a.out_dir:
        with open(os.path.join(a.out_dir, "report.json"), "w") as f:
            f.write(text + "\n")
        with open(os.path.join(a.out_dir, "report.md"), "w") as f:
            f.write(markdown(rep))
    print(markdown(rep))
    return 0 if rep["summary"]["succeeded"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
