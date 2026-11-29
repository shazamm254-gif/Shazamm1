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

## Step 1 — find proven Shorts

```
python3 tools/proven/run.py discover "<niche>" --count <N>
```

This uses the YouTube Data API when a key is available (free, 10k units a
day; `search.list` costs 100) and caches every response in `data/cache/`
for 24 hours. If it stops on quota, say so in one line and stop.

**With no key**, use the vidIQ MCP instead — it needs no key and costs
5 credits a call:

- `vidiq_outliers` with `contentType="short"`, `keyword=<niche>`,
  `minViews=1000000`, `publishedWithin="oneYear"`, `limit=25`
- Write the results to a JSON array with the fields `discover.py` emits
  (`id, title, description, channel, channel_id, views, subscribers,
  seconds, outlier, published`), then:
  `python3 tools/proven/run.py discover "<niche>" --source found.json`

Rank by outlier score (views ÷ subscribers) first, views second. A 3M-view
Short on a 20K-sub channel beats a 3M-view Short on a 10M-sub channel,
because that means the format won rather than the channel.

## Step 2 — format cards

`discover` already writes `formats/<video_id>.json` for the top 5 and
prints each card's hook type, beat count, timing and ending. Transcripts
come from `youtube-transcript-api`; if that fails for a video, fall back to
`vidiq_video_transcript` (5 credits), and if that fails too the card is
built from the title and description and records that in
`transcript_source`. Say which was used.

The `formats/` library accumulates, so later runs can reuse a winning
skeleton without searching again. Check it before spending any quota.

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

```
python3 tools/proven/run.py build script.json --image-dir <folder>
```

Voices each beat separately with edge-tts `en-US-GuyNeural`, measures each
beat's real length and holds that beat's image for exactly that long (not
an even split), burns captions, renders 1080x1920, and writes to
`output/proven/<date>_<topic>/`: `final.mp4`, `report.md`, `upload.txt`.
It copies the MP4 to `~/storage/downloads/` when that exists.

## Finish

Send `final.mp4` to the user with `SendUserFile`. Then say, in a few lines
only: which Short you learned from and its outlier score, what format you
kept, what the overlap percentage was, and any `[CHECK]` facts. Nothing
else.
