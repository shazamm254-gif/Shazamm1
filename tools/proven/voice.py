#!/usr/bin/env python3
"""The free voice for PROVEN REMIX: edge-tts, en-US-GuyNeural.

Subclasses the pipeline's existing TTSProvider so it drops into anything
that already takes one; the paid providers there are untouched.

edge-tts talks to speech.platform.bing.com through aiohttp, which does not
read HTTPS_PROXY on its own. In a sandbox whose egress is a local proxy
that means a DNS failure rather than a refusal, which looks like the host
being down. Passing the proxy explicitly is the whole fix.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from pathlib import Path

PIPE = Path(__file__).resolve().parents[1] / "render_pipeline"
if str(PIPE) not in sys.path:
    sys.path.insert(0, str(PIPE))

from pipeline.providers.tts import TTSProvider  # noqa: E402

DEFAULT_VOICE = "en-US-GuyNeural"


def _proxy() -> str | None:
    for k in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"):
        v = os.environ.get(k)
        if v:
            return v
    return None


class EdgeTTSProvider(TTSProvider):
    def __init__(self, voice: str = DEFAULT_VOICE, rate: str = "+0%",
                 pitch: str = "+0Hz"):
        self.voice = voice
        self.rate = rate
        self.pitch = pitch

    def synthesize(self, text: str, out_path: str) -> str:
        import edge_tts

        mp3 = out_path if out_path.endswith(".mp3") else out_path + ".mp3"

        async def go():
            c = edge_tts.Communicate(text, self.voice, rate=self.rate,
                                     pitch=self.pitch, proxy=_proxy())
            await c.save(mp3)

        asyncio.run(go())
        if not os.path.exists(mp3) or os.path.getsize(mp3) == 0:
            raise RuntimeError(
                "edge-tts produced no audio. If this is a sandbox, "
                "speech.platform.bing.com has to be reachable."
            )
        if mp3 != out_path:
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", mp3,
                            "-ar", "48000", "-ac", "1", "-c:a", "pcm_s16le",
                            out_path], check=True)
            os.remove(mp3)
        return out_path


def get_voice(name: str = "edge", config=None, rate: str = "+0%") -> TTSProvider:
    """edge (default, free) or anything the existing factory knows.

    `rate` matters for PROVEN REMIX: the skeleton being copied includes
    the source's words-per-second, and a stock read is far slower than a
    punchy Shorts delivery. Without it a script written to the card's own
    word counts lands half as long again as the card.
    """
    if name in ("edge", "edge-tts", None):
        return EdgeTTSProvider(rate=rate)
    from pipeline.providers.tts import get_tts_provider
    from pipeline.config import Config
    return get_tts_provider(name, config or Config())


if __name__ == "__main__":
    out = sys.argv[2] if len(sys.argv) > 2 else "/tmp/voice_test.wav"
    EdgeTTSProvider().synthesize(sys.argv[1], out)
    print(out)
