---
description: Find million-view Shorts in a niche, learn the format, and make an original Short that uses it.
argument-hint: [niche] [count=N]
allowed-tools: Bash, Read, Write, Edit, Glob, Grep, SendUserFile, mcp__vidIQ__vidiq_outliers, mcp__vidIQ__vidiq_video_transcript, mcp__HF_Direct__dynamic_space
---

# PROVEN REMIX — `/proven $ARGUMENTS`

Copy the **format**, never the content. Run the whole thing yourself: the
user is on an Android phone, will not open a terminal, and does not edit
video. Never hand them a command to run.

Parse `$ARGUMENTS`: the niche is everything before any `count=N`; `count`
defaults to 1.

## Step 1 — the Short to learn from

**The usual case: Rodney hands one over.** He finds the videos himself. He
will give a link and what the stats said; he cannot get transcripts. Build
the card straight from that — no search, no quota:

```
python3 tools/proven/run.py card "<link>" --title "..." \
    --views 8.9M --subs 1.1M --length 0:59 --channel "..." [--beats 5]
```

If he also pastes the spoken words, drop them in
`data/transcripts/<video_id>.txt` first and the card is built on what was
actually said instead of on the title. Say which it was.

Without a transcript the beat shape is a guess from the title, and the
card records that. If he says how many beats he counted, pass `--beats`.

**If he asks you to search instead**, `run.py discover "<niche>"` uses the
YouTube Data API when a key is available (10k units a day, `search.list`
costs 100, responses cached 24h); with no key use the vidIQ MCP
`vidiq_outliers` (5 credits, `contentType="short"`, `minViews=1000000`),
write the rows to JSON with the fields `discover.py` emits, and pass
`--source found.json`. Screen out re-upload farms: engagement under ~1%,
or the same title several times from one channel.

Rank by outlier score (views ÷ subscribers) first, views second. A 3M-view
Short on a 20K-sub channel beats a 3M-view Short on a 10M-sub channel,
because that means the format won rather than the channel.

## Step 2 — format cards

Cards land in `formats/<video_id>.json` with hook type, beat count,
per-beat seconds, pace and ending. The `formats/` library accumulates, so
check it before searching or spending anything.

## Step 3 — write the new script (you do this; no template)

Read the strongest card. Write a **new** script that keeps the skeleton
and changes everything else:

- same hook **type**, same number of beats, same per-beat seconds
  (match `card["beats"][i]["seconds"]` within ~15%)
- same `words_per_second` pace, so it lands at the same length
- same kind of ending (loop / cliffhanger / CTA)
- a **different specific topic or angle** in the niche
- completely new wording, and facts you can actually back up

Mark anything you are not certain of by setting `"check": true` on that
beat. Do not state a number you have not verified.

Write `script.json` next to the build:

```json
{
  "topic": "short slug-ish topic",
  "title": "the chosen title",
  "titles": ["option 1", "option 2", "option 3"],
  "description": "two lines for the YouTube description",
  "hashtags": ["#a", "#b", "#c", "#d", "#e"],
  "source_card": "formats/<video_id>.json",
  "beats": [
    {"text": "spoken line",
     "caption": "ON-SCREEN TEXT",
     "image_prompt": "what to draw for this beat",
     "check": false}
  ]
}
```

Generate one image per beat from the `image_prompt`s — FLUX on HuggingFace
via `mcp__HF_Direct__dynamic_space` (`mcp-tools/FLUX.1-Krea-dev`,
`width:720, height:1280`) is free. Save them in one folder named so they
sort in beat order (`00.png`, `01.png`, …). If image generation is out of
quota, carry on: the renderer fills missing beats with the pipeline's own
placeholder art rather than failing.

## Step 4 — originality guard (automatic, before any render)

`run.py build` refuses to render if any sentence is copied, if word-trigram
overlap with the source transcript is above 15%, or if the title reuses
more than half the source's content words. If it refuses, rewrite and run
it again. Report the overlap percentage either way.

Never download, re-upload, crop, mirror or reuse any part of the source
video, its audio, its music or its thumbnail.

## Step 5 — render and package

**Rodney records the voice.** Pass what he sends with `--vo`:

```
python3 tools/proven/run.py build script.json --image-dir <folder> --vo <read>
```

`--vo` takes either shape:

- **a folder of one file per beat**, sorted in beat order — nothing is
  inferred, each file's length *is* its beat's length. Prefer this, and
  ask for it this way when he offers a choice.
- **one file of the whole read** — the beat boundaries are found in it by
  energy envelope, stable speech-run detection and the same pace-banded
  DP the Dreadline aligner uses. Interior boundaries land within ~25 ms
  when there is a breath between beats.

It **refuses** rather than guess: too few separable stretches of speech
for the beat count, the wrong number of files, or no split that puts every
beat at a rate a person can produce (0.10–0.45 s/syllable). A refusal
prints what it saw. Fix the input and run again; never force it through.

Send the script text to Rodney *before* he records, so he reads the beats
in order with a clear breath between them.

With no `--vo` it falls back to edge-tts `en-US-GuyNeural`, free, for a
draft he can check before recording.

Either way each image is held for its beat's measured length, captions are
burned, output is 1080x1920, and `output/proven/<date>_<topic>/` gets
`final.mp4`, `report.md` and `upload.txt`.

## Finish

Send `final.mp4` to the user with `SendUserFile`. Then say, in a few lines
only: which Short you learned from and its outlier score, what format you
kept, what the overlap percentage was, and any `[CHECK]` facts. Nothing
else.
