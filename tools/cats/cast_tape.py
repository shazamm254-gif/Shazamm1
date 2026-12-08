#!/usr/bin/env python3
"""Cast tape for Cats Confess.

Six characters have to stay recognisable across ten episodes and beyond,
and the brief defines them by voice before anything else: raspy diva,
deadpan, mafia whisper, twitchy, fast and defensive, smooth corporate.
That is a casting problem, and casting is cheap to get wrong late and
cheap to test early -- so this renders every character saying their own
signature line, over a name card, as one file to listen to.

Each part is a stock neural voice pushed off its default by rate and
pitch. The separation that matters is not which voice sounds best on its
own but whether any two are confusable in the first second of a Short,
with the sound low, on a phone. Hence the spread: three male registers
set well apart, one child voice, one female lead, and the air fryer the
only calm, unhurried thing in the kitchen.
"""

from __future__ import annotations

import asyncio
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "proven"))
from voice import _proxy  # noqa: E402

W, H = 1080, 1920
FONT_DIR = Path("/usr/share/fonts/truetype/roboto/hinted")
F_BOLD = FONT_DIR / "Roboto-Bold.ttf"
F_MED = FONT_DIR / "Roboto-Medium.ttf"
F_REG = FONT_DIR / "Roboto-Regular.ttf"

# name, object, voice, rate, pitch, accent colour, the line they say
CAST = [
    ("MANGO", "Orange tabby", "en-US-RogerNeural", "+12%", "+8Hz", (232, 136, 48),
     "I knocked it off the table. I made eye contact first. That was the point."),
    ("DUCHESS", "Old grey longhair", "en-US-AriaNeural", "-12%", "-14Hz", (168, 170, 178),
     "That is not your chair. That is the chair I permit you to use."),
    ("VINCENT", "Black cat", "en-US-ChristopherNeural", "-8%", "-6Hz", (120, 110, 160),
     "I was never stuck. I was considering my options. For forty minutes. In a drawer."),
    ("BISCUIT", "Kitten", "en-US-AnaNeural", "+25%", "+30Hz", (230, 110, 120),
     "I have not slept since Tuesday! I bit your ankle. I don't know why. My body did it."),
    ("TERRENCE", "Enormous tabby", "en-US-AndrewNeural", "-10%", "-14Hz", (198, 156, 86),
     "I was fed at seven. I have informed the household that I was not. "
     "I am not fat. I am diversified."),
    ("THE DOG", "Golden retriever", "en-US-BrianNeural", "+6%", "+0Hz", (240, 198, 110),
     "Hi. I've been waiting to say that for a while. I didn't want to interrupt."),
]


def wrap(draw, text, fnt, max_w):
    out, cur = [], ""
    for word in text.split():
        t = (cur + " " + word).strip()
        if draw.textlength(t, font=fnt) <= max_w:
            cur = t
        else:
            out.append(cur)
            cur = word
    if cur:
        out.append(cur)
    return out


def card(name, obj, voice, accent, line, out):
    img = Image.new("RGB", (W, H), (14, 15, 18))
    d = ImageDraw.Draw(img)

    # a wide accent band behind the name, so the character reads at a glance
    d.rectangle((0, 560, W, 572), fill=accent)

    f_obj = ImageFont.truetype(str(F_MED), 42)
    d.text((90, 470), obj.upper(), font=f_obj, fill=accent)

    size = 132 if len(name) <= 7 else 92
    f_name = ImageFont.truetype(str(F_BOLD), size)
    d.text((90, 610), name, font=f_name, fill=(245, 245, 245))

    f_line = ImageFont.truetype(str(F_REG), 52)
    y = 880
    for l in wrap(d, line, f_line, W - 180):
        d.text((90, y), l, font=f_line, fill=(205, 208, 214))
        y += 76

    f_v = ImageFont.truetype(str(F_REG), 34)
    d.text((90, H - 260), voice, font=f_v, fill=(110, 116, 126))
    img.save(out, quality=94)


async def say(text, voice, rate, pitch, out):
    import edge_tts
    c = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch, proxy=_proxy())
    await c.save(out)


def dur(p):
    return float(subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", p], capture_output=True, text=True).stdout.strip())


def main():
    build = ROOT / "output" / "cats" / "_build"
    build.mkdir(parents=True, exist_ok=True)
    segs = []

    for i, (name, obj, voice, rate, pitch, accent, line) in enumerate(CAST):
        mp3 = str(build / f"v{i}.mp3")
        wav = str(build / f"v{i}.wav")
        asyncio.run(say(line, voice, rate, pitch, mp3))
        # a beat of air after each part so the tape does not run together
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", mp3,
                        "-af", "apad=pad_dur=0.7", "-ar", "48000", "-ac", "1",
                        "-c:a", "pcm_s16le", wav], check=True)
        png = str(build / f"c{i}.jpg")
        card(name, obj, voice, accent, line, png)

        seg = str(build / f"s{i}.mp4")
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-loop", "1", "-i", png,
                        "-i", wav, "-c:v", "libx264", "-t", f"{dur(wav):.3f}",
                        "-r", "25", "-pix_fmt", "yuv420p", "-c:a", "aac",
                        "-b:a", "160k", "-ar", "48000", "-shortest", seg],
                       check=True)
        segs.append(seg)
        print(f"  {name:<14} {voice:<26} {dur(wav):5.2f}s")

    lst = build / "list.txt"
    lst.write_text("".join(f"file '{Path(s).resolve()}'\n" for s in segs))
    out = ROOT / "output" / "cats" / "cast_tape.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
                    "-i", str(lst), "-c:v", "libx264", "-preset", "medium",
                    "-crf", "20", "-pix_fmt", "yuv420p",
                    "-af", "loudnorm=I=-14:TP=-2.0:LRA=11",
                    "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
                    "-movflags", "+faststart", str(out)], check=True)
    print(f"\n{out}  {dur(str(out)):.1f}s")


if __name__ == "__main__":
    main()
