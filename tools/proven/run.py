#!/usr/bin/env python3
"""PROVEN REMIX orchestrator.

Two phases, because the middle of this job is a judgement call that no
template does well:

    run.py discover "<niche>"        steps 1-2: find winners, write cards
    run.py build  script.json        steps 3-5: guard, render, package

Between them the assistant reads the chosen format card and writes a new
script against its skeleton. Keeping that out of a template is deliberate:
"same hook type, same beat count, different subject, new words, facts that
hold up" is not something a string formatter can be trusted with, and the
originality guard in step 4 is there precisely because the writing step is
the one that can go wrong.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "tools" / "render_pipeline"))

import format_card as fc           # noqa: E402
import originality                 # noqa: E402

OUT_ROOT = ROOT / "output" / "proven"
PHONE_DL = Path.home() / "storage" / "downloads"


# ------------------------------------------------------------- discover
def phase_discover(niche: str, count: int, source: str) -> dict:
    print(f"STEP 1  find proven Shorts in {niche!r}")
    if source == "youtube":
        import discover as disc
        try:
            rows = disc.discover(niche)
        except disc.QuotaExhausted as e:
            print(f"\nSTOPPED: YouTube API quota exhausted ({e}).")
            print("It resets at midnight Pacific. Nothing was written.")
            raise SystemExit(2)
    else:
        rows = json.loads(Path(source).read_text())

    if not rows:
        print("No Shorts cleared the 1,000,000-view bar for that niche.")
        raise SystemExit(3)

    print(f"\nSTEP 2  break down the top {min(5, len(rows))}")
    cards = []
    for v in rows[:5]:
        text, src = fc.fetch_transcript(v["id"])
        card = fc.build_card(v, text, src)
        path = fc.save(card)
        cards.append(card)
        print(f"  {card['video_id']}  outlier {card['outlier_score']}x  "
              f"hook={card['hook_type']}  beats={card['beat_count']}  "
              f"{card['total_seconds']}s  end={card['ending_type']}  "
              f"transcript={src}")
        print(f"    -> formats/{path.name}")

    picks = cards[:max(1, count)]
    print(f"\nStrongest: {picks[0]['video_id']} "
          f"({picks[0]['outlier_score']}x outlier)")
    return {"niche": niche, "cards": [c["video_id"] for c in picks],
            "picked": picks}


# ---------------------------------------------------------------- build
def load_images(image_dir: str | None, n: int, build_dir: Path,
                prompts: list[str]) -> list[str]:
    """One image per beat. Supplied images win; anything missing is filled
    by the pipeline's own placeholder provider so a run always finishes."""
    out: list[str] = []
    supplied = {}
    if image_dir:
        d = Path(image_dir)
        for p in sorted(d.glob("*")):
            if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
                supplied[len(supplied)] = str(p)
    from pipeline.providers.images import get_image_provider
    from pipeline.config import Config
    ph = None
    for i in range(n):
        if i in supplied:
            out.append(supplied[i])
            continue
        if ph is None:
            ph = get_image_provider("placeholder", Config())
            print("    (placeholder art for beats with no supplied image)")
        p = str(build_dir / f"gen_{i:02d}.png")
        cfg = Config()
        ph.generate(prompts[i] if i < len(prompts) else "abstract", p,
                    cfg.WIDTH, cfg.HEIGHT,
                    context={"rank": 0, "slug": "proven", "index": i,
                             "is_thumbnail": False})
        out.append(p)
    return out


def phase_build(script_path: str, image_dir: str | None, voice_name: str,
                max_overlap: float, voiceover: str | None = None,
                pause: float | None = None) -> dict:
    spec = json.loads(Path(script_path).read_text())
    card = json.loads((ROOT / spec["source_card"]).read_text()) \
        if not os.path.isabs(spec["source_card"]) \
        else json.loads(Path(spec["source_card"]).read_text())

    beats = spec["beats"]
    new_text = " ".join(b["text"] for b in beats)
    source_text = " ".join(b["text"] for b in card["beats"])

    print("STEP 4  originality guard")
    guard = originality.check(new_text, spec["title"], source_text,
                              card["title"], max_overlap)
    print(f"  trigram overlap {guard['overlap_percent']}% "
          f"(limit {guard['max_overlap']}%)")
    if not guard["passed"]:
        for r in guard["reasons"]:
            print(f"  FAIL: {r}")
        for s in guard["copied_sentences"]:
            print(f"        copied: {s[:90]}")
        raise SystemExit(4)
    print("  passed -- nothing copied, title is new wording")

    date = dt.date.today().isoformat()
    slug = "".join(ch if ch.isalnum() else "_" for ch in spec["topic"].lower())[:40].strip("_")
    out_dir = OUT_ROOT / f"{date}_{slug}"
    build_dir = out_dir / "_build"
    # Both of these, not just out_dir: load_images writes placeholder art
    # into build_dir, and it is evaluated as an argument to render() --
    # which is where build_dir used to be created. With images supplied
    # the placeholder path is never taken, so this only broke on the one
    # route that exists for when image generation is unavailable.
    out_dir.mkdir(parents=True, exist_ok=True)
    build_dir.mkdir(parents=True, exist_ok=True)

    if voiceover:
        print(f"STEP 3  render (cut to the supplied read, {voiceover})")
    else:
        print("STEP 3  render (one voice pass per beat, image held to its own length)")
    import render as rnd
    import vo as vo_mod
    from voice import get_voice
    try:
        res = rnd.render(beats,
                         load_images(image_dir, len(beats), build_dir,
                                     [b.get("image_prompt", "") for b in beats]),
                         str(out_dir / "final.mp4"),
                         get_voice(voice_name, rate=spec.get("voice_rate", "+0%")),
                     str(build_dir),
                         voiceover=voiceover, pause=pause)
    except vo_mod.CannotAlign as e:
        print(f"\nSTOPPED: {e}")
        print("\nNothing was rendered. A boundary in the wrong place puts the "
              "picture on the wrong words for a whole beat, so this refuses "
              "rather than guess.")
        raise SystemExit(5)

    print("STEP 5  package")
    write_report(out_dir, spec, card, guard, res)
    write_upload(out_dir, spec)

    final = out_dir / "final.mp4"
    delivered = None
    if PHONE_DL.is_dir():
        delivered = PHONE_DL / f"{date}_{slug}.mp4"
        shutil.copy2(final, delivered)
        print(f"  copied to {delivered}")
    else:
        print("  ~/storage/downloads not present -- the file is delivered in chat")

    print(f"\n{final}  {res['seconds']}s")
    return {"out_dir": str(out_dir), "final": str(final),
            "seconds": res["seconds"], "overlap": guard["overlap_percent"],
            "phone_copy": str(delivered) if delivered else None}


def write_report(out_dir: Path, spec: dict, card: dict, guard: dict, res: dict):
    checks = [b["text"] for b in spec["beats"] if b.get("check")]
    extra = spec.get("check_notes", [])
    lines = [
        f"# {spec['title']}", "",
        f"*Generated {dt.date.today().isoformat()} by PROVEN REMIX.*", "",
        "## The Short we learned from", "",
        f"- **Source:** [{card['title']}]({card['source_url']})",
        f"- **Channel:** {card['channel']} — {card['subscribers']:,} subscribers",
        f"- **Views:** {card['views']:,}",
        f"- **Outlier score:** {card['outlier_score']}x "
        f"(views ÷ subscribers — above 1 means the format out-performed the channel)",
        f"- **Length:** {card['total_seconds']}s across {card['beat_count']} beats "
        f"at {card['words_per_second']} words/sec",
        f"- **Transcript source:** {card['transcript_source']}", "",
        "### Why it worked", "", card["why_it_went_viral"], "",
        "## What we kept — the format", "",
        f"- Hook type: **{card['hook_type']}**",
        f"- Beat count: **{card['beat_count']}**, same per-beat timing shape",
        f"- Ending: **{card['ending_type']}**",
        f"- Title pattern: `{card['title_pattern']}`", "",
        "## What we changed — everything else", "",
        f"- **Topic:** {spec['topic']}",
        "- Every word of the script is new.",
        "- Visuals are generated for this script; nothing from the source "
        "video, its audio, its music or its thumbnail is used.", "",
        "## Originality check", "",
        f"- Word-trigram overlap with the source transcript: "
        f"**{guard['overlap_percent']}%** (limit {guard['max_overlap']}%)",
        f"- Verbatim sentences copied: **{len(guard['copied_sentences'])}**",
        f"- Title reuses source wording: **{'yes' if guard['title_too_close'] else 'no'}**",
        "", "## Render", "",
        f"- `final.mp4` — {res['seconds']}s, 1080x1920",
        f"- Voice: {res.get('voice', 'edge-tts en-US-GuyNeural')}",
        f"- Per-beat lengths: {', '.join(f'{d}s' for d in res['beat_seconds'])}",
        "", "## Facts to verify", "",
    ]
    if checks or extra:
        for c in checks:
            lines.append(f"- [CHECK] {c}")
        for c in extra:
            lines.append(f"- [CHECK] {c}")
    else:
        lines.append("None flagged.")
    lines += ["", "## Script", ""]
    for i, b in enumerate(spec["beats"], 1):
        lines.append(f"{i}. {b['text']}")
    (out_dir / "report.md").write_text("\n".join(lines) + "\n")


def write_upload(out_dir: Path, spec: dict):
    titles = spec.get("titles") or [spec["title"]]
    tags = spec.get("hashtags", [])
    txt = ["TITLE OPTIONS", ""]
    txt += [f"{i}. {t}" for i, t in enumerate(titles[:3], 1)]
    txt += ["", "DESCRIPTION", "", spec.get("description", ""), "",
            "HASHTAGS", "", " ".join(tags[:5]), ""]
    (out_dir / "upload.txt").write_text("\n".join(txt))


def main():
    import argparse
    p = argparse.ArgumentParser(description="PROVEN REMIX")
    sub = p.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("discover")
    d.add_argument("niche")
    d.add_argument("--count", type=int, default=1)
    d.add_argument("--source", default="youtube",
                   help="'youtube' (API) or a JSON file of pre-found videos")

    c = sub.add_parser("card", help="format card from a Short you were given")
    c.add_argument("rest", nargs=argparse.REMAINDER)

    b = sub.add_parser("build")
    b.add_argument("script")
    b.add_argument("--image-dir", default=None)
    b.add_argument("--voice", default="edge")
    b.add_argument("--vo", default=None,
                   help="a recorded read to cut to: one file per beat in a "
                        "folder, or one file of the whole read")
    b.add_argument("--pause", type=float, default=None,
                   help="with a single --vo file, force the pause threshold "
                        "instead of choosing the most stable one")
    b.add_argument("--max-overlap", type=float,
                   default=originality.DEFAULT_MAX_OVERLAP)

    a = p.parse_args()
    if a.cmd == "discover":
        r = phase_discover(a.niche, a.count, a.source)
        print(json.dumps({"cards": r["cards"]}, indent=2))
    elif a.cmd == "card":
        import supplied
        sys.argv = ["supplied"] + a.rest
        supplied.main()
    else:
        phase_build(a.script, a.image_dir, a.voice, a.max_overlap,
                    a.vo, a.pause)


if __name__ == "__main__":
    main()
