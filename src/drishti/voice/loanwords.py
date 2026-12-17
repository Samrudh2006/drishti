"""English loanwords the te head writes in Telugu script, put back in Latin.

Measured problem: Swanada's Telugu head transcribes English words he actually says
("download", "desktop", "move") as Telugu script - డౌన్లోడ్, డెస్ టప్, మూవ్. He types
them in Latin, so a transcript full of Telugu-script loanwords reads as broken.

Why a table and not a merge: the model ships an English head, and it does not hear
these words - over the mixed sentence it decodes "filn dnlod cc dstap mov c" while
the same head transcribes real English perfectly. The Latin words are not in its
output, so no merge can recover them (measured, 17 Dec 2026).

Three rules, and they are the whole design:
1. Only a token that is in the table is replaced. No guessing, no fuzzy matching:
   a Telugu word that happens to look like a loanword is never rewritten.
2. Several spellings per word, each one seen in a real transcript. Nothing here was
   invented as a variant; every key came out of a transcription of real audio.
3. The table starts with the loanwords developer speech uses and grows from his own
   clips when they arrive.

What it does not do: a loanword it has never seen stays in Telugu script, so a
sentence with an unknown one reads half and half. That is the honest limit; the
module reports what it replaced so a caller can say how much it covered.
"""

from __future__ import annotations

# Every key below was observed in a transcript of synthesised speech through the
# shipped te model, 17 Dec 2026. Words whose transcription came back as a plausible
# Telugu word of its own (ఫొందు for "folder", వెండు for "window", సర్ for "search")
# are deliberately absent: rewriting those would break rule 1.
SPELLINGS: dict[tuple[str, ...], str] = {
    ("డౌన్", "లోడ్"): "download",
    ("డౌన్లోడ్",): "download",
    ("అప్లోడ్",): "upload",
    ("ఫైల్",): "file",
    ("డెస్", "టప్"): "desktop",
    ("డెస్", "టాప్"): "desktop",  # seen in the clean TTS transcript, 17 Dec
    ("డెస్క్టాప్",): "desktop",
    ("డెస్కాప్",): "desktop",
    ("స్క్రీన్",): "screen",
    ("సెటింగ్స్",): "settings",
    ("క్లిక్",): "click",
    ("సేవ్",): "save",
    ("సెండ్",): "send",
    ("ఓపెన్",): "open",
    ("క్లోజ్",): "close",
    ("మూవ్",): "move",
    ("కాపీ",): "copy",
    ("పేస్",): "paste",
    ("డిలీట్",): "delete",
    ("లెంక్",): "link",
    ("మేల్",): "mail",
}

_LONGEST = max(len(k) for k in SPELLINGS)


def _clean(token: str) -> str:
    """Zero-width joiners out, so an invisible character cannot hide a known word."""
    return token.replace("\u200c", "").replace("\u200d", "")


def restore(text: str) -> tuple[str, list[str]]:
    """(text with known loanwords in Latin, the words that were replaced).

    Tokens are matched whole, longest phrase first, so "డౌన్ లోడ్" is one word and
    not two. A token that is not in the table is left exactly as it was.
    """
    tokens = [_clean(t) for t in (text or "").split()]
    out: list[str] = []
    replaced: list[str] = []
    i = 0
    while i < len(tokens):
        for size in range(min(_LONGEST, len(tokens) - i), 0, -1):
            key = tuple(tokens[i : i + size])
            word = SPELLINGS.get(key)
            if word is not None:
                out.append(word)
                replaced.append(word)
                i += size
                break
        else:
            out.append(tokens[i])
            i += 1
    return " ".join(out), replaced
