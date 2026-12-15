#!/usr/bin/env python3
"""Generate an image without spending anyone's credits.

NOT FOR MERCH. Three things were measured on the free tier and all three
rule it out for anything that goes on a product:

  * every image comes back with "pollinations.ai" burned into the bottom
    right. `nologo=true` is accepted and ignored -- it is a paid feature
    now. Stripping someone's mark to sell the result is a licensing
    question, not a cropping one.
  * output is capped at 768 square whatever width and height ask for,
    which is a third of the pixels a print file needs.
  * `model=flux` appears not to be honoured either. Asked twice, in two
    different wordings, for a flat isolated graphic on black, it returned
    photographs of a person wearing a t-shirt, with invented lettering on
    it -- both the subject and the style wrong.

It is still a real route for a scratch image nobody sells. For the merch
set, use the vidIQ generator.

The merch set stalled three times in one evening on three different
metered services -- a daily GPU allowance, a credit balance on a billing
cycle, and a connector returning a malformed response -- and none of
those failures had anything to do with the work. This is the route that
does not run out: Pollinations serves FLUX over a plain GET with no key
and no account.

It is rate limited rather than quota'd, which is a much better shape of
limit to have: one image every 45 seconds per network, and the refusal
says how long to wait. So this waits and carries on instead of failing.
Five designs take about four minutes, which is still faster than waiting
for a credit cycle.

Two things worth knowing about the endpoint. It answers a refusal with
HTTP 402 and a JSON body, but with the same content type a browser would
accept for a picture, so a naive download writes the error text into a
.png and the failure only surfaces later as a corrupt file. Every
response is checked for an image header before it is kept. And the seed
is part of the URL, so a retry has to carry a new one or the service may
simply return the same cached answer to the same request.

  gen_image.py "a prompt" --out art.png --size 1280

The other two routes in the original plan are not here, and should not
be. vidIQ generation is an MCP tool, not an HTTP call a script can make,
so it stays a decision at the call site rather than a hidden fallback.
Local diffusion has no GPU in this container to run on.
"""

from __future__ import annotations

import argparse
import json
import random
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ENDPOINT = "https://image.pollinations.ai/prompt/"
MAGIC = (b"\x89PNG", b"\xff\xd8\xff", b"RIFF", b"GIF8")

# The documented free limit is one image per 45s per network. Waiting the
# service's own suggested time plus a margin beats guessing.
FLOOR_WAIT = 8.0
MAX_WAIT = 90.0


def looks_like_image(blob: bytes) -> bool:
    return any(blob.startswith(m) for m in MAGIC)


def wait_from(body: bytes, default: float) -> float:
    """How long the service asked us to wait, if it said."""
    try:
        msg = json.loads(body).get("error", {}).get("message", "")
    except Exception:
        return default
    m = re.search(r"Retry after (\d+)", msg)
    return min(float(m.group(1)) + 3.0, MAX_WAIT) if m else default


def generate(prompt: str, out: str, size: int = 1280, model: str = "flux",
             tries: int = 8, seed: int | None = None) -> dict:
    wait = FLOOR_WAIT
    last = ""
    for attempt in range(1, tries + 1):
        s = seed if seed is not None else random.randint(1, 10_000_000)
        url = (ENDPOINT + urllib.parse.quote(prompt, safe="")
               + f"?width={size}&height={size}&model={model}"
               f"&nologo=true&seed={s}")
        try:
            with urllib.request.urlopen(url, timeout=300) as r:
                blob = r.read()
            if looks_like_image(blob):
                with open(out, "wb") as f:
                    f.write(blob)
                return {"out": out, "bytes": len(blob), "seed": s,
                        "attempts": attempt}
            # 200 with a non-image body: treat exactly like a refusal.
            last = blob[:200].decode("utf-8", "replace")
            pause = wait_from(blob, wait)
        except urllib.error.HTTPError as e:
            body = e.read()
            last = f"HTTP {e.code}: {body[:200].decode('utf-8', 'replace')}"
            pause = wait_from(body, wait)
        except Exception as e:                       # timeout, reset, DNS
            last = f"{type(e).__name__}: {e}"
            pause = wait

        if attempt == tries:
            break
        print(f"    attempt {attempt} failed ({last[:90]}) -- "
              f"waiting {pause:.0f}s", flush=True)
        time.sleep(pause)
        wait = min(wait * 1.6, MAX_WAIT)

    raise RuntimeError(f"{tries} attempts failed, last: {last}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("prompt")
    ap.add_argument("--out", required=True)
    ap.add_argument("--size", type=int, default=1280)
    ap.add_argument("--model", default="flux")
    ap.add_argument("--seed", type=int)
    ap.add_argument("--tries", type=int, default=8)
    a = ap.parse_args()
    r = generate(a.prompt, a.out, a.size, a.model, a.tries, a.seed)
    print(f"{r['out']}  {r['bytes']:,} bytes  seed {r['seed']}  "
          f"({r['attempts']} attempt{'s' if r['attempts'] > 1 else ''})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
