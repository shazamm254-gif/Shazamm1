#!/usr/bin/env python3
"""
Word timings with no transcriber at all, off the read's own splices.

  python3 align_from_splices.py --audio vo.wav --script script.txt \
      --splices vo.splices.json --out words.json --beats beats.srt

The other two aligners here need something that already listened to the
audio: align_from_srt.py wants a transcriber's cues, align_script.py wants
pocketsphinx. On a machine with neither -- which is this one, since the
proxy blocks HuggingFace and pocketsphinx is not installed -- there is
still enough information to do the job, because nothing about the words is
actually unknown. The script IS the transcript. The only question is the
clock.

And the read answers most of that question itself. A generated voiceover
is rendered a paragraph at a time and spliced together, which leaves a run
of exact digital zero at every paragraph break. fill_dead_air.py records
those positions before it fills them in, and they are measurements, not
guesses: thirteen paragraphs means twelve known boundaries, each accurate
to the sample.

That is the whole trick. Pinning the paragraphs first turns one 225-word
alignment into thirteen small ones, each over a span whose start and end
are known, and -- the part that matters -- puts a hard wall between them.
An error inside a paragraph stays inside that paragraph.

Why not just use the longest pauses in the finished file: tried it, and it
took two of the reader's dramatic pauses for paragraph breaks and missed
two real ones, which threw whole paragraphs several seconds onto the wrong
span. A pause for effect is longer than some real breaks. Duration cannot
tell them apart; digital silence can.

Inside a paragraph, sentences are assigned to measured runs of speech by a
small dynamic program, and words are spread across their sentence by
syllable count, because "masterpiece" takes longer to say than "it". The
assignment is the same idea as snap_beats.py, but bounded: over a whole
read that search has too many ways to go wrong, and on this episode it
drifted six seconds by the middle.
"""

import argparse
import json
import math
import re
import subprocess

import numpy as np

VOWELS = 'aeiouy'


# Syllables in a spoken number, by how many digits it has. "200" is
# "two hundred", three; "20" is "twen-ty", two. Rough on purpose -- the
# point is only that 200 is not one syllable.
DIGIT_SYL = {1: 1, 2: 2, 3: 3, 4: 4, 5: 5, 6: 5}


def syllables(w):
    """Vowel groups, with a silent terminal 'e' discounted.

    Crude, and mostly it does not need to be better: it only divides a
    span whose length is already known between the words in it, so being
    one out moves a boundary by tens of milliseconds.

    Two cases are not that forgiving, because they are wrong by whole
    seconds rather than by one syllable, and both are ordinary in a
    science script. An acronym is read out letter by letter, so DNA is
    three syllables where the vowel rule sees one. Digits are read as
    words, so BC200 is "bee see two hundred", five syllables, where the
    vowel rule sees none at all and falls through to one. A sentence
    built out of those -- "It's called BC200." -- then looks four times
    faster than it was really read, which is enough to push it outside
    the plausible band and have a correct alignment refused.

    An all-capital token is taken to be an acronym. That assumes the
    script is written in sentence case, which these are; the captions
    are uppercased at render time, not here."""
    raw = re.sub(r'[^A-Za-z0-9]', '', w)
    if not raw:
        return 1

    # Digits are spoken, not spelled: count each run of them as a number.
    n = 0
    for run in re.findall(r'\d+', raw):
        n += DIGIT_SYL.get(len(run), len(run))
    letters = re.sub(r'\d', '', raw)
    if not letters:
        return max(1, n)

    if letters.isupper() and len(letters) > 1:
        # Read letter by letter. W is the only one worth more than a
        # syllable, at three.
        return max(1, n + sum(3 if c == 'W' else 1 for c in letters))

    letters = letters.lower()
    c, prev = 0, False
    for ch in letters:
        v = ch in VOWELS
        if v and not prev:
            c += 1
        prev = v
    if letters.endswith('e') and c > 1:
        c -= 1
    return max(1, n + c)


def envelope(audio, sr=48000, win=0.02, hop=0.005):
    raw = subprocess.run(
        ['ffmpeg', '-nostdin', '-v', 'error', '-i', audio,
         '-f', 'f32le', '-ac', '1', '-ar', str(sr), '-'],
        capture_output=True, check=True).stdout
    x = np.frombuffer(raw, np.float32).astype(np.float64)
    w, h = int(win * sr), int(hop * sr)
    n = (len(x) - w) // h
    e = np.sqrt(np.array([(x[i * h:i * h + w] ** 2).mean() for i in range(n)]))
    return 20 * np.log10(e + 1e-12), h / sr, len(x) / sr


def speech_runs(db, hop, min_pause=0.12, below=35.0):
    """Stretches of actual talking, and the gaps between them.

    Threshold is relative to the read's own speech level rather than a
    fixed dBFS, so it does not need retuning per read -- a fixed floor was
    what disagreed with the splice map the first time this was tried."""
    thr = np.percentile(db, 90) - below
    act = db > thr
    d = np.diff(np.concatenate(([0], act.astype(np.int8), [0])))
    s, e = np.nonzero(d == 1)[0], np.nonzero(d == -1)[0]
    runs = [[a * hop, b * hop] for a, b in zip(s, e)]
    # Join runs separated by less than a breath; those splits are inside
    # words, not between them.
    out = [runs[0]]
    for r in runs[1:]:
        if r[0] - out[-1][1] < min_pause:
            out[-1][1] = r[1]
        else:
            out.append(r)
    return [tuple(r) for r in out]


def split_sentences(text):
    return [s.strip() for s in re.split(r'(?<=[.!?])\s+', text.strip())
            if s.strip()]


# The range of speaking rates a person can actually produce. Below the
# floor the words do not fit in the time; above the ceiling nobody is
# still reading a sentence, they have stopped.
PACE_LO, PACE_HI = 0.10, 0.45

# How much the silences count against the speech when deciding where a
# sentence ends. Anywhere from 0.15 to 1.0 gives the same answer on every
# read here, which is the point: the gaps either separate the candidates
# or they do not, and the exact number is not load-bearing.
GAP_WEIGHT = 0.3


def assign(sents, runs, band=True):
    """Which consecutive runs belong to which sentence, by least error.

    Every sentence gets at least one run and every run is used, so the
    only freedom is where the joins go.

    Cost is each sentence's rate against the reader's own average rate,
    as a ratio -- not the gap in seconds between the share it got and the
    share its syllables predict. The difference decides the answer. A
    surplus second on a two-syllable fragment trebles its length, while
    the same second inside an eighteen-syllable sentence stretches it by
    a fifth; measured in seconds those two errors are identical, so the
    cheapest place to put a run the search cannot otherwise account for
    is always the shortest sentence -- which is precisely where it is
    least likely to belong. That is not hypothetical: scored in seconds
    this gave "A child's drawing." 2.9 seconds and "Nothing." 1.6, rather
    than admit the reader had drawn breath twice inside the long sentence
    before them.

    With `band`, a partition that puts any sentence outside PACE_LO..HI
    is not scored at all. That is the same band pace_report checks
    afterwards, so the search looks for an answer the check will accept
    instead of finding one by a different measure and being refused. The
    check still runs: it is cheap, and a constraint and its verification
    should not be the same line of code. Pass band=False for the best fit
    regardless -- worth having when nothing fits, because a readable
    table of what went wrong beats a bare refusal.

    The silences are evidence too, and scoring speech alone threw them
    away. Which pause is a full stop is the entire question here, and a
    sentence that swallows a pause longer than the ones on either side of
    it is reading the waveform backwards. So every gap a sentence absorbs
    is charged against it, measured against the median gap in the read.
    The number of absorbed gaps is fixed before the search starts -- it
    is the surplus of runs over sentences -- so this cannot push the
    answer toward more or fewer joins. It only decides which gaps get
    swallowed, which is exactly the ambiguity it is there to settle."""
    ns, nr = len(sents), len(runs)
    if ns > nr:                       # more sentences than pauses to put
        return None                   # them in: fall back to a flat spread
    syl = [max(sum(syllables(w) for w in s.split()), 1) for s in sents]
    dur = [b - a for a, b in runs]
    gaps = [runs[i + 1][0] - runs[i][1] for i in range(nr - 1)]
    ref = sum(dur) / sum(syl)              # the reader's own average rate
    ref_gap = float(np.median(gaps)) if gaps else 1.0
    pen = np.concatenate(([0.0], np.cumsum([(g / max(ref_gap, 1e-6)) ** 2
                                            for g in gaps])))
    cum = np.concatenate(([0.0], np.cumsum(dur)))
    INF = float('inf')
    best = np.full((ns + 1, nr + 1), INF)
    back = np.zeros((ns + 1, nr + 1), int)
    best[0][0] = 0.0
    for i in range(1, ns + 1):
        for j in range(i, nr - (ns - i) + 1):
            for k in range(i - 1, j):
                if best[i - 1][k] == INF:
                    continue
                pace = max((cum[j] - cum[k]) / syl[i - 1], 1e-6)
                if band and not PACE_LO <= pace <= PACE_HI:
                    continue
                c = (best[i - 1][k] + math.log(pace / ref) ** 2
                     + GAP_WEIGHT * (pen[j - 1] - pen[k]))
                if c < best[i][j]:
                    best[i][j], back[i][j] = c, k
    if best[ns][nr] == INF:
        return None
    cuts, j = [], nr
    for i in range(ns, 0, -1):
        k = back[i][j]
        cuts.append((k, j))
        j = k
    return list(reversed(cuts))


def lay_words(words, spans):
    """Spread words across one sentence's speech, skipping its pauses."""
    syl = [syllables(w) for w in words]
    talk = sum(b - a for a, b in spans)
    rate = talk / max(1, sum(syl))
    out, si, t = [], 0, spans[0][0]
    for w, s in zip(words, syl):
        need = rate * s
        while si < len(spans) - 1 and t + need > spans[si][1] + 1e-9:
            left = max(0.0, spans[si][1] - t)
            need -= left
            si += 1
            t = spans[si][0]
        out.append({'text': w, 'start': round(t, 3),
                    'end': round(min(t + need * 0.92, spans[si][1]), 3),
                    'probability': 0.0})
        t += need
    return out


def stable_runs(db, hop, lo=0.20, hi=0.95, step=0.05, min_count=1):
    """The run count that holds over the widest range of thresholds.

    A count that appears at one threshold and nowhere else is a
    coincidence of where the scan happened to land. The real structure of
    a read is the one that survives moving the threshold around, and on
    episode 2 that was twenty runs across every value from 0.20 to 0.65 --
    while eighteen, the number that happened to match the sentence count,
    appeared at exactly one.

    Stability only decides between answers that could be right. A count
    below `min_count` cannot carry the units being aligned -- one run for
    five beats is not a reading of the audio, it is the detector declining
    to find any boundary -- so those counts are dropped before the vote
    rather than allowed to win it on width. A phone recording made in a
    quiet room is exactly where this bites: the noise floor is so far
    below the voice that the lowest thresholds already swallow every
    pause, and that one-run answer holds over more of the scan than the
    true structure does."""
    seen = {}
    for thr in np.arange(lo, hi, step):
        runs = speech_runs(db, hop, float(thr))
        seen.setdefault(len(runs), []).append((float(thr), runs))
    usable = {k: v for k, v in seen.items() if k >= min_count} or seen
    best = max(usable.items(), key=lambda kv: (len(kv[1]), -kv[0]))
    mid = best[1][len(best[1]) // 2]
    return best[0], mid[0], mid[1], {k: len(v) for k, v in seen.items()}


def pace_report(sents, spans):
    """Seconds per syllable for each sentence, and whether it is possible.

    This is the check that separates a correct assignment from one that
    merely has the right number of pieces. A sentence given a fifth of a
    second for four words did not happen, however neat the count looked."""
    out = []
    for s, sp in zip(sents, spans):
        syl = sum(syllables(w) for w in s.split())
        dur = sum(b - a for a, b in sp)
        out.append(dur / max(syl, 1))
    return out


def by_sentence_pauses(a, paras, db, hop):
    """Align when the read has no splice map, off its pauses alone.

    A read delivered as MP3 has no exact digital zero in it, so the
    splice map fill_dead_air records is gone and the aligner's usual
    anchor with it. The pauses are still there, though, and a reader who
    stops between sentences has left one boundary per sentence rather
    than one per paragraph.

    The count is not taken on trust. The threshold is chosen for
    stability rather than for matching, sentences are fitted to runs by
    the same dynamic program the paragraph path uses when there are more
    runs than sentences, and every sentence's pace is checked afterwards.
    An alignment that is seconds out still looks plausible in a JSON
    file; it only shows up on screen.

    Stability is the right default, but it assumes the reader's pauses
    fall into two clear groups. A commercial TTS voice reads to an even
    metre and does not oblige: the gaps at a sentence end and the gaps
    inside one differ by a tenth of a second, so no count holds over a
    wide band and the most stable answer can be four runs for eleven
    sentences. `--pause` names the threshold directly for that case.
    It is not a way round the check -- the pace band still has to pass,
    and that is a different test from the count, since a threshold that
    splits in the wrong places leaves some sentence reading at an
    impossible rate. Use it when the search cannot find the structure,
    never to make a refusal go away."""
    sents = [s for p in paras for s in split_sentences(p)]
    if a.pause is not None:
        runs = speech_runs(db, hop, a.pause)
        n, thr, hist = len(runs), a.pause, {}
        print(f'{len(sents)} sentences; {n} speech runs at the given '
              f'{thr:.2f}s threshold (stability search skipped)')
    else:
        n, thr, runs, hist = stable_runs(db, hop)
        print(f'{len(sents)} sentences; {n} speech runs hold across the '
              f'widest band of thresholds (using {thr:.2f}s)')
    if n != len(sents) and hist:
        print(f'   run counts seen: '
              + ', '.join(f'{k}x{v}' for k, v in sorted(hist.items())))

    if n == len(sents):
        plan = [(i, i + 1) for i in range(n)]
    elif n > len(sents):
        plan = assign(sents, runs)
        if plan is None:
            plan = assign(sents, runs, band=False)
            if plan is None:
                raise SystemExit('could not fit the sentences to the runs')
            print(f'   no arrangement of these runs reads at a possible '
                  f'rate -- the script does not match what was said')
        print(f'   {n - len(sents)} sentence(s) span more than one run -- '
              f'the reader paused mid-sentence')
    else:
        raise SystemExit(
            f'only {n} speech runs for {len(sents)} sentences: the reader ran '
            f'sentences together, so the pauses cannot say where they '
            f'divide. Use --splices, or re-cut the script to the read.')

    spans = [runs[i:j] for i, j in plan]
    pace = pace_report(sents, spans)
    rows = []
    bad = []
    for s, sp, pc in zip(sents, spans, pace):
        rows.append((s, lay_words(s.split(), sp)))
        flag = '' if PACE_LO <= pc <= PACE_HI else '   <-- IMPOSSIBLE'
        if flag:
            bad.append((s, pc))
        print(f'  {sp[0][0]:6.2f}-{sp[-1][1]:6.2f}s  {pc:.3f} s/syl  '
              f'{s[:44]}{flag}')
    if bad:
        raise SystemExit(
            f'{len(bad)} sentence(s) landed at an impossible speaking rate '
            f'(outside {PACE_LO}-{PACE_HI} s/syllable), so the runs are not '
            f'lined up with the sentences. Fix the script to match what was '
            f'actually read, or supply --splices.')

    flat = [w for _s, ws in rows for w in ws]
    json.dump({'version': 'sentence-pauses', 'words': flat}, open(a.out, 'w'))
    print(f'{len(flat)} words, pace {min(pace):.3f}-{max(pace):.3f} '
          f's/syllable -> {a.out}')
    if a.beats:
        lines = []
        for k, (s, ws) in enumerate(rows, 1):
            lines.append(f'{k}\n{srt_time(ws[0]["start"])} --> '
                         f'{srt_time(ws[-1]["end"])}\n{s}\n')
        open(a.beats, 'w').write('\n'.join(lines))
        print(f'{len(rows)} sentence(s) -> {a.beats}')


def srt_time(t):
    h = int(t // 3600); m = int(t % 3600 // 60); s = t % 60
    return f'{h:02d}:{m:02d}:{s:06.3f}'.replace('.', ',')


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--audio', required=True)
    p.add_argument('--script', required=True)
    p.add_argument('--splices', default=None,
                   help='the .splices.json fill_dead_air.py wrote')
    p.add_argument('--sentence-pauses', action='store_true',
                   help='no splice file: the reader paused at every '
                        'sentence, so use the measured pauses directly')
    p.add_argument('--out', required=True)
    p.add_argument('--beats', default=None, help='also write a sentence SRT')
    p.add_argument('--min-pause', type=float, default=0.12)
    p.add_argument('--pause', type=float, default=None,
                   help='with --sentence-pauses, the silence that counts as '
                        'a sentence break, instead of searching for the most '
                        'stable one. For an even-metred TTS read where no '
                        'count holds. The pace check still has to pass.')
    a = p.parse_args()

    paras = [q.strip() for q in open(a.script).read().split('\n\n') if q.strip()]
    db, hop, dur = envelope(a.audio)

    if a.sentence_pauses:
        return by_sentence_pauses(a, paras, db, hop)

    if not a.splices:
        raise SystemExit('need --splices or --sentence-pauses')
    runs = speech_runs(db, hop, a.min_pause)
    rec = [s['start'] for s in json.load(open(a.splices))['splices']]

    need = len(paras) - 1
    if len(rec) < need:
        raise SystemExit(f'{len(rec)} splices for {need} paragraph breaks -- '
                         f'the read was not spliced per paragraph')
    cuts = rec[:need]
    print(f'{len(paras)} paragraphs, {len(runs)} speech runs, '
          f'{len(rec)} splices')

    # Split the runs into paragraphs at the measured splices.
    buckets, k = [[] for _ in paras], 0
    for r in runs:
        while k < need and r[0] >= cuts[k] - 0.05:
            k += 1
        buckets[k].append(r)

    rows, flat = [], 0
    for k, (para, rs) in enumerate(zip(paras, buckets)):
        sents = split_sentences(para)
        if not rs:
            raise SystemExit(f'paragraph {k + 1} has no speech in it')
        plan = assign(sents, rs)
        if plan is None:
            plan = assign(sents, rs, band=False)
        if plan is None:
            flat += 1
            plan = [(0, len(rs))] * 1
            rows += lay_words(para.split(), rs)
            note = f'{len(sents)} sentence(s) over {len(rs)} run(s), spread'
        else:
            for s, (i, j) in zip(sents, plan):
                rows += lay_words(s.split(), rs[i:j])
            note = f'{len(sents)} sentence(s) -> {len(rs)} run(s)'
        print(f'  p{k + 1:<2} {rs[0][0]:6.2f}-{rs[-1][1]:6.2f}s  {note}')

    json.dump({'version': 'splices', 'words': rows}, open(a.out, 'w'))
    print(f'{len(rows)} words -> {a.out}'
          + (f'   ({flat} paragraph(s) had more sentences than pauses)'
             if flat else ''))

    if a.beats:
        lines, i, n = [], 0, 0
        for para in paras:
            for s in split_sentences(para):
                m = len(s.split())
                n += 1
                lines.append(f'{n}\n{srt_time(rows[i]["start"])} --> '
                             f'{srt_time(rows[i + m - 1]["end"])}\n{s}\n')
                i += m
        open(a.beats, 'w').write('\n'.join(lines))
        print(f'{n} sentence(s) -> {a.beats}')


if __name__ == '__main__':
    main()
