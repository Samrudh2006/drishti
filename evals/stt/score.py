"""WER and CER with one documented normalization, and the script mix of an output."""
import re
import unicodedata

PUNCT = re.compile(r"[^\w\s]", re.UNICODE)

def normalize(text):
    text = unicodedata.normalize("NFKC", text).lower()
    text = PUNCT.sub(" ", text)
    return " ".join(text.split())

def _edit(ref, hyp):
    prev = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, 1):
        cur = [i]
        for j, h in enumerate(hyp, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (r != h)))
        prev = cur
    return prev[-1]

def wer(ref, hyp):
    r, h = normalize(ref).split(), normalize(hyp).split()
    return _edit(r, h) / len(r) if r else float("nan"), len(r)

def cer(ref, hyp):
    r = normalize(ref).replace(" ", "")
    h = normalize(hyp).replace(" ", "")
    return _edit(list(r), list(h)) / len(r) if r else float("nan")

def script_share(text, lo, hi):
    letters = [c for c in text if unicodedata.category(c).startswith("L")]
    if not letters:
        return 0.0
    return sum(1 for c in letters if lo <= ord(c) <= hi) / len(letters)
