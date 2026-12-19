"""Instant commands in the languages the grammar did not speak yet.

The lane in `instant.py` answers English, Telugu, Hindi and the romanized Telugu-English
he talks in. Everyone else's request waited for a model call, which is a slower answer
for a command that has no ambiguity in it: "rolar para baixo" is a scroll down exactly
as "scroll down" is.

So each of those languages gets one list of whole phrases, and nothing else: a phrase in
the list is rewritten to the English phrase the families in `instant.py` already answer,
and a phrase that is not in the list goes to the planner untouched. There is no second
grammar here and no number of its own - a notch is still 120 px and a page is still 85%
of the frame, because the distance is decided in one place, by the English grammar.

Why whole phrases and not words: every one of these families ends in a keystroke or a
line typed into whatever has focus. A word-level guess in Chinese has no spaces to tell
"go back" from "go back and search for Jev"; a wrong match types the wrong thing. An
exact list can only fail by not matching, which costs one model call - the same price as
before this module existed.

Where the phrases come from: each table is the list a native speaker of that language
wrote in the upstream tracker (the issue is named in the table), reviewed by them. This
file's author did not invent them, and `tests/corpus/instant_phrases.json` holds the same
phrases with their source so a phrase cannot ship without one. A language whose phrases
nobody has written down yet is not guessed at here: it stays with the planner.

Out of scope, deliberately, and the same scope the upstream proposals drew: `open <app>`,
`type <text>` and `press <chord>` in these languages. Each needs a rule for where the
name or the text starts and stops, and that rule is a grammar rather than a phrase list.
A half-written grammar is worse than a model call, so those sentences still go to the
planner.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from typing import TypedDict

__all__ = ["PhraseTable", "TABLES", "TableInfo", "inventory", "spoken_command"]

# Punctuation a person ends a sentence with, in the scripts these tables carry. It is
# stripped from the end only: a quote is never stripped, because quoted text is text to
# act on ("type “scroll down”") and never a command.
_TRAILING = " \t.!?。！？،؛؟…"


@dataclass(frozen=True)
class PhraseTable:
    """One language: whole phrases, and the English phrase each of them means.

    ``polite`` is the words a person wraps a request in ("please", "você pode"), removed
    from the front before the phrase is looked up, the same way the English lane removes
    "please" and "can you". ``spaceless`` is for a script written without spaces between
    words, where a recogniser may still hand back a space: the phrase is compared both as
    typed and with every space taken out.
    """

    code: str  # what the intent reports the sentence was said in
    name: str  # for a report a person reads
    source: str  # where the phrases come from
    phrases: dict[str, str]
    polite: tuple[str, ...] = ()
    spaceless: bool = False

    def clean(self, text: str) -> str:
        """The sentence as this table compares it: folded, one-spaced, no politeness."""
        out = " ".join(unicodedata.normalize("NFKC", text or "").casefold().split())
        out = out.strip(_TRAILING)
        changed = True
        while changed:
            changed = False
            for word in self.polite:
                if not out.startswith(word):
                    continue
                # A polite word is a whole word: "pode rolar" loses "pode", and
                # "poderoso" keeps every letter. A script written without spaces
                # has no space to check, so the next character is the check.
                rest = out[len(word) :]
                if rest and rest[0].isascii() and not rest[0].isspace():
                    continue
                out = rest.lstrip(" ,،").strip()
                changed = True
        return out

    def lookup(self, text: str) -> str | None:
        """The English phrase `text` means in this language, or None."""
        said = self.clean(text)
        if not said:
            return None
        for key in (said, said.replace(" ", "")) if self.spaceless else (said,):
            if key in self.phrases:
                return self.phrases[key]
        return None


# -- Simplified Chinese, from upstream#929 (a native speaker's own list) --------------
# No spaces between words, so every phrase is whole and nothing is matched by word.
_CHINESE = PhraseTable(
    code="zh",
    name="Simplified Chinese",
    source="upstream#929, charlie-chen-plus",
    polite=("请", "請", "帮我", "幫我", "麻烦", "麻煩"),
    spaceless=True,
    phrases={
        "向下滚动": "scroll down",
        "往下滚": "scroll down",
        "下滚": "scroll down",
        "向上滚动": "scroll up",
        "往上滚": "scroll up",
        "上滚": "scroll up",
        "下一页": "scroll down a page",
        "向下翻页": "scroll down a page",
        "往下翻一页": "scroll down a page",
        "上一页": "scroll up a page",
        "向上翻页": "scroll up a page",
        "往上翻一页": "scroll up a page",
        "查找": "find",
        "页面内查找": "find",
        "后退": "back",
        "返回上一页": "back",
        "前进": "go forward",
        "刷新": "reload",
        "刷新页面": "reload",
        "重新加载": "reload",
        "新标签页": "new tab",
        "打开新标签页": "new tab",
        "撤销": "undo",
        "撤回": "undo",
        "下一个标签页": "next tab",
        "上一个标签页": "previous tab",
        "放大": "zoom in",
        "缩小": "zoom out",
        "点击": "click",
        "点一下": "click",
        "双击": "double click",
        "右键": "right click",
        "右击": "right click",
        "再来一次": "again",
        "继续": "again",
        "再滚一点": "a little more",
    },
)

# -- Urdu, from upstream#952 (a native Urdu speaker's own list) ----------------------
# The Roman Urdu phrases that use the same words as Hindi ("neeche scroll karo", "naya
# tab kholo") are not repeated here: the Hindi table already answers them, and a second
# copy would only be a second thing to keep in step. These are the ones it does not.
_URDU = PhraseTable(
    code="ur",
    name="Urdu",
    source="upstream#952, Atiqumer",
    polite=("براہ کرم", "ذرا", "zara"),
    phrases={
        "نیچے سکرول کرو": "scroll down",
        "اوپر سکرول کرو": "scroll up",
        "نیا ٹیب کھولو": "new tab",
        "کلک کرو": "click",
        "دوبارہ": "again",
        "ek page neeche": "scroll down a page",
        "zoom barhao": "zoom in",
        "zoom kam karo": "zoom out",
        "is page par dhundo": "find",
        "wapas jao": "back",
        "page refresh karo": "reload",
    },
)

# -- Bangla, from upstream#1063 (a native speaker's own list, both scripts) ----------
_BANGLA = PhraseTable(
    code="bn",
    name="Bangla",
    source="upstream#1063, AbuSufian777",
    polite=("অনুগ্রহ করে", "দয়া করে"),
    phrases={
        "নিচে স্ক্রল করো": "scroll down",
        "উপরে স্ক্রল করো": "scroll up",
        "niche scroll koro": "scroll down",
        "upore scroll koro": "scroll up",
        "ক্লিক করো": "click",
        "ডাবল ক্লিক": "double click",
        "রাইট ক্লিক": "right click",
        "click koro": "click",
        "এই পেজে খোঁজো": "find",
        "ei page e khujo": "find",
        "পিছনে যাও": "back",
        "pichone jao": "back",
        "সামনে যাও": "go forward",
        "samne jao": "go forward",
        "রিলোড করো": "reload",
        "reload koro": "reload",
        "নতুন ট্যাব খোলো": "new tab",
        "notun tab kholo": "new tab",
        "আনডু করো": "undo",
        "undo koro": "undo",
    },
)

# -- Brazilian Portuguese, from upstream#1150 and the native-speaker review on it ----
# The issue's author and a second native speaker tested these phrases against the
# upstream lane side by side, so the list is theirs, not this file's.
_PORTUGUESE = PhraseTable(
    code="pt",
    name="Brazilian Portuguese",
    source="upstream#1150, theobarros22 and tiagovilasboas",
    polite=("por favor", "por gentileza", "você pode", "voce pode", "pode"),
    phrases={
        "rolar para baixo": "scroll down",
        "rola para baixo": "scroll down",
        "desce": "scroll down",
        "rolar para cima": "scroll up",
        "rola para cima": "scroll up",
        "rolar 3 páginas para baixo": "scroll down 3 pages",
        "rolar duas páginas para baixo": "scroll down 2 pages",
        "rola meia página pra cima": "scroll up half a page",
        "desce a página": "scroll down a page",
        "sobe a página": "scroll up a page",
        "rola um pouco pra baixo": "scroll down a little",
        "rola muito pra baixo": "scroll down a lot",
        "rola pra baixo um pouco": "scroll down a little",
        "próxima aba": "next tab",
        "aba anterior": "previous tab",
        "nova aba": "new tab",
        "aumentar o zoom": "zoom in",
        "diminui o zoom": "zoom out",
        "voltar": "back",
        "volta": "back",
        "atualizar a página": "reload",
        "desfazer": "undo",
        "desfaz isso": "undo",
        "clicar": "click",
        "clica": "click",
        "clique duplo": "double click",
        "de novo": "again",
        "mais um pouco": "a little more",
    },
)

# -- Korean, from upstream#951 (a Korean speaker's own list) --------------------------
# Korean puts the verb last and is written with spaces, so these are whole phrases and
# nothing else: the polite endings the issue normalises away ("해줘", "해주세요") are
# written into each phrase rather than stripped by a rule this table would have to guess
# at. The phrases the issue lists for copy, paste and closing a tab are not here: the
# English grammar has no family for them, and mapping them to one it does have would
# press the wrong key.
_KOREAN = PhraseTable(
    code="ko",
    name="Korean",
    source="upstream#951, atukunare",
    phrases={
        "스크롤 아래로": "scroll down",
        "스크롤 내려줘": "scroll down",
        "아래로 스크롤": "scroll down",
        "스크롤 다운": "scroll down",
        "스크롤 위로": "scroll up",
        "스크롤 올려줘": "scroll up",
        "스크롤 업": "scroll up",
        "페이지 아래로": "scroll down a page",
        "한 페이지 내려줘": "scroll down a page",
        "페이지 위로": "scroll up a page",
        "한 페이지 올려줘": "scroll up a page",
        "반 페이지 내려줘": "scroll down half a page",
        "맨 위로": "scroll up a lot",
        "맨 아래로": "scroll down a lot",
        "찾기": "find",
        "페이지에서 찾기": "find",
        "뒤로": "back",
        "뒤로 가기": "back",
        "이전 페이지": "back",
        "앞으로": "go forward",
        "앞으로 가기": "go forward",
        "새로고침": "reload",
        "리프레시": "reload",
        "새 탭": "new tab",
        "새 탭 열어줘": "new tab",
        "다음 탭": "next tab",
        "다음 탭으로 가줘": "next tab",
        "이전 탭": "previous tab",
        "이전 탭으로 이동해줘": "previous tab",
        "확대": "zoom in",
        "줌 인": "zoom in",
        "축소": "zoom out",
        "줌 아웃": "zoom out",
        "클릭": "click",
        "여기 클릭": "click",
        "눌러": "click",
        "더블클릭": "double click",
        "두 번 클릭": "double click",
        "우클릭": "right click",
        "오른쪽 클릭": "right click",
        "다시": "again",
        "한 번 더": "again",
        "계속": "again",
        "조금 더": "a little more",
        "좀 더": "a little more",
    },
)

# -- Tamil and Tanglish, from upstream#999 (a Tamil speaker's own list) ---------------
# Tamil is verb-final, and the issue writes both the Tamil script and the romanised
# Tanglish people actually type, English loanwords inside a Tamil sentence included.
# Every phrase here is whole, so the mixed-script ones are exact strings rather than a
# rule about where the English word starts. The verb-last forms the issue shows for an
# arbitrary app or key ("chrome open pannu", "enter press pannu") are not in this list:
# they are composed by the Tamil grammar in `instant.py`, which is the one place a name
# or a chord can be read out of the sentence.
_TAMIL = PhraseTable(
    code="ta",
    name="Tamil and Tanglish",
    source="upstream#999, tusharravindran",
    phrases={
        "கீழே ஸ்க்ரோல் பண்ணு": "scroll down",
        "கீழே scroll பண்ணு": "scroll down",
        "keela scroll pannu": "scroll down",
        "mela scroll pannu": "scroll up",
        "konjam keela scroll pannu": "scroll down a little",
        "3 thadava keela scroll pannu": "scroll down 3",
        "மூணு தடவை கீழே ஸ்க்ரோல்": "scroll down 3",
        "keela 5 thadava scroll": "scroll down 5",
        "rendu page keela": "scroll down 2 pages",
        "ரெண்டு பக்கம் கீழே": "scroll down 2 pages",
        "ara page mela": "scroll up half a page",
        "adutha page": "scroll down a page",
        "அடுத்த பக்கம்": "scroll down a page",
        "மறுபடியும்": "again",
        "marupadiyum": "again",
        "இன்னும் கொஞ்சம்": "a little more",
        "innum konjam": "a little more",
        "பின்னாடி போ": "back",
        "pinnadi po": "back",
        "back போ": "back",
        "munnadi po": "go forward",
        "reload pannu": "reload",
        "புது டேப் திற": "new tab",
        "புது tab open பண்ணு": "new tab",
        "இந்த page-ல தேடு": "find",
        "அன்டூ பண்ணு": "undo",
        "செயல்தவிர்": "undo",
        "undo pannu": "undo",
        "adutha tab": "next tab",
        "பெரிதாக்கு": "zoom in",
        "zoom in pannu": "zoom in",
        "சிறிதாக்கு": "zoom out",
        "இங்கே கிளிக் பண்ணு": "click",
        "inga click pannu": "click",
        "டபுள் கிளிக் பண்ணு": "double click",
        "rendu thadava click pannu": "double click",
        "right click பண்ணு": "right click",
    },
)

TABLES: tuple[PhraseTable, ...] = (_CHINESE, _URDU, _BANGLA, _PORTUGUESE, _KOREAN, _TAMIL)


def spoken_command(text: str) -> tuple[str, str] | None:
    """The English phrase `text` means in one of these languages, and which one.

    Whole phrases only: a sentence that carries one of these phrases inside a longer ask
    ("后退然后搜索 Jev", "rola até o final e clica em comprar") is not this module's, and
    goes to the planner with every word it was said with.
    """
    for table in TABLES:
        canonical = table.lookup(text)
        if canonical is not None:
            return canonical, table.code
    return None


class TableInfo(TypedDict):
    """One row of the published count: which language, how many phrases, who wrote them."""

    code: str
    name: str
    phrases: int
    source: str


def inventory() -> list[TableInfo]:
    """Every language table: its code, its name, how many phrases it ships and who wrote
    them. This is the number the product may quote, counted here from the tables
    themselves rather than written down anywhere a table can drift away from."""
    return [
        {"code": table.code, "name": table.name, "phrases": len(table.phrases), "source": table.source}
        for table in TABLES
    ]
