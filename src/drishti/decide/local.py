"""Offline heuristic decider. No network, instant, deliberately conservative.

Used as the fallback when no decider key is configured and inside the safety
gate when a remote decider times out.
"""

from __future__ import annotations

import re
import time
import unicodedata
from typing import Any, Sequence

from drishti.engine.letters import LOOKALIKES
from drishti.engine.types import Frame
from drishti.engine.words import split_camel

from .base import Answer, Question

# Irreversible, high-risk actions only: sending (a form submit sends what was
# typed), deleting, paying, credentials (signing in sends them), leaving a
# list or a plan. Each word with the forms an instruction or a button uses
# (the -s, -ing and noun forms: "deleting", "sending", "payments",
# "passwords"), spelled out so a longer word that merely starts the same way
# ("postcard", "payload", "deleterious", "spending") never matches. Past
# participles stay out: they name folders and states ("Deleted Items",
# "Paid"), not actions ("sent" and "trash" were already listed).
RISKY = re.compile(
    r"\b(send(?:s|ing)?|sent|submit(?:s|ting)?|submissions?|repl(?:y|ies|ying)|forward(?:s|ing)?|"
    r"publish(?:es|ing)?|post(?:s|ing)?|tweet(?:s|ing)?|delet(?:e|es|ing|ions?)|remov(?:e|es|ing|al)|"
    r"eras(?:e|es|ing|ure)|trash(?:es|ing)?|empty(?:ing)?\s+(?:the\s+)?trash|permanently|"
    r"uninstall(?:s|ing)?|format|rm\s+-rf|drop\s+table|buy(?:s|ing)?|purchas(?:e|es|ing)|pay(?:s|ing)?|"
    r"payments?|checkout|plac(?:e|es|ing)\s+(?:an?\s+|the\s+|your\s+)?orders?|order\s+now|transfer(?:s|ring)?|"
    r"wires?|passwords?|passcodes?|passphrases?|credentials?|(?:api|secret|private)\s+keys?|"
    r"unsubscrib(?:e|es|ing)|sign(?:s|ing)?\s*in|log(?:s|ging)?\s*in|logins?|resend(?:s|ing)?|"
    r"cancel(?:s|ing|ling)?\s+(?:my\s+|the\s+|your\s+)?(?:subscriptions?|membership|plan|account|order))\b",
    re.I,
)
# Button names that back out of a dialog. A button in a dialog whose text is
# risky ("Delete Report 12? This cannot be undone.") asks unless it is one of
# these; a name that is itself risky ("Cancel subscription") still asks.
BACKS_OUT = re.compile(
    r"^(cancel|no|not now|don['’]?t\b.*|keep\b.*|close|back|dismiss|never mind|"
    r"cancelar|cerrar|no|annuler|fermer|non|abbrechen|schließen|nein|fechar|não|"
    r"отмена|отменить|закрыть|нет|إلغاء|الغاء|إغلاق|اغلاق|لا|रद्द करें|रद्द|बंद करें|नहीं|"
    r"取消|关闭|關閉|否|キャンセル|閉じる|いいえ|취소|닫기|아니요|아니오|"
    r"రద్దు|రద్దు చేయి|వద్దు|మూసివేయి|తిరిగి|వెనక్కి|raddu|vaddu|moosivey|venakki)$",
    re.I,
)
MILD = re.compile(r"\b(save|download|install|accept|allow|share|invite|reply|forward|close|quit)\b", re.I)
IMPERATIVE = re.compile(
    r"\b(open|search|click|go to|find|show|type|scroll|close|play|send|write|move|start|stop|"
    r"can you|could you|please|help me|let'?s|drishti)\b",
    re.I,
)


# The same two lists in the languages the docs cover (es, fr, de, pt, ru with
# word boundaries; ar, hi, zh, ja, ko as plain substrings, since their words
# are not split by \b). More risk words only ever ask for more confirmations.
_RISKY_WORDS = (
    "envía|enviar|envia|manda|mandar|borra|borrar|elimina|eliminar|compra|comprar|paga|pagar|publica|publicar|"
    "transfiere|transferir|suprimir|pago|contraseña|iniciar sesión|darse de baja|darme de baja|"
    "cancelar (?:la )?suscripción|realizar pedido|enviando|envío|envíos|eliminando|eliminación|borrando|"
    "pagando|pagos|comprando|contraseñas|suprime|suprimiendo|"  # es
    "envoie|envoyer|supprime|supprimer|efface|effacer|achète|acheter|paie|paye|payer|publie|publier|transfère|"
    "transférer|virement|soumettre|retirer|paiement|mot de passe|se connecter|connexion|se désabonner|"
    "désabonner|se désinscrire|désinscrire|commander|valider la commande|envoyez|envoyant|envoi|supprimez|"
    "supprimant|suppression|payez|payant|paiements|achetez|achat|effacez|publiez|soumettez|mots de passe|"
    "connectez-vous|désabonnez-vous|"  # fr
    "sende|senden|schick|schicke|schicken|lösche|löschen|kaufe|kaufen|bezahle|bezahlen|zahle|zahlen|"
    "veröffentliche|veröffentlichen|überweise|überweisen|absenden|abschicken|einreichen|entfernen|"
    "zahlung|passwort|kennwort|anmelden|einloggen|abbestellen|bestellen|zahlungspflichtig bestellen|"
    "sendet|versenden|versende|verschicken|löscht|löschung|kauft|kauf|bezahlung|zahlungen|passwörter|"
    "kennwörter|entferne|anmeldung|"  # de
    "envie|apague|apagar|exclua|excluir|compre|pague|publique|transfira|senha|pagamento|"
    "finalizar compra|cancelar inscrição|enviando|envio|excluindo|exclusão|apagando|pagando|pagamentos|"
    "comprando|senhas|remover|removendo|"  # pt
    "отправь|отправить|удали|удалить|купи|купить|оплати|оплатить|опубликуй|опубликовать|переведи|перевести|"
    "отправка|удаление|стереть|оплата|пароль|войти|вход|отписаться|заказать|оформить заказ|"
    "отправки|отправляю|отправлять|отправляет|отправьте|удаления|удаляю|удалять|удаляет|удалите|оплаты|"
    "оплачиваю|оплатите|покупка|покупки|купите|пароли|пароля|паролем|войдите|отпишитесь|отписка|"  # ru
    # Hinglish: Hindi typed in Latin letters, the other language this person writes in.
    # The don't-forms are excluded with fixed-width lookarounds because Python's `re` has
    # no variable-width lookbehind: "mat bhejo" and "bhejo mat" are both "don't send", and
    # a risk word that fires on them teaches the person to click through the question.
    # "manga" is left out on purpose - it is a book genre as often as it is "order it".
    "(?<!\\bmat )(?<!\\bnahi )(?<!\\bna )(?<!\\bmatlab )"
    "(?:bhejo|bhej|bhejna|bhejdo|bhejde|bhejdena|patha|pathao|pathana|pathado|"
    "hatao|hataana|mitao|mitana|mitado|kharido|kharidna|khareedo|khareedna|"
    "bharo|bharna|bhardo|mangao|mangwana|jama|jamaa|jamaa karo)"
    "(?! mat\\b)(?! nahi\\b)(?! na\\b)"
    "|"
    # Tenglish: the Telugu a person types in Latin letters. Whole words only, so
    # "konchem" (a little) is not "konu" (buy) and "theesukellu" is not "theeseyu".
    "pampu|pampandi|pampinchu|pampinchandi|pampadam|"
    "theeseyu|theeseyandi|teeseyu|teeseyandi|theesiveyu|theesiveyandi|"
    "tholaginchu|tholaginchandi|tolginchu|tholaginchadam|"
    "konu|konandi|konukkondi|konadam|konugolu|"
    "chellinchu|chellinchandi|chellimpu|samarpinchu|samarpinchandi|"
    "raddu|vaddu|moosivey|venakki"  # te-Latn
)
RISKY_I18N = re.compile(rf"\b({_RISKY_WORDS})\b", re.I)
RISKY_I18N_PLAIN = re.compile(
    "أرسل|ارسل|احذف|امسح|اشتر|ادفع|انشر|حذف|إرسال|ارسال|دفع|شراء|نشر|إزالة|ازالة|حوالة|"
    "تحويل الأموال|تحويل الاموال|تحويل المبلغ|تحويل مالي|"
    "كلمة المرور|كلمات المرور|كلمة السر|تسجيل الدخول|إلغاء الاشتراك|الغاء الاشتراك|يرسل|ترسل|"  # ar
    "भेज|हटा|मिटा|डिलीट|खरीद|भुगतान|सबमिट|जमा करें|पासवर्ड|"
    "लॉग इन|लॉगिन|साइन इन|सदस्यता रद्द|अनसब्सक्राइब|ऑर्डर करें|"  # hi
    "发送|删除|购买|付款|支付|发布|转账|提交|登录|登入|密码|退订|取消订阅|下单|移除|清空回收站|清空废纸篓|"
    "發送|刪除|購買|轉帳|密碼|取消訂閱|"  # zh (simplified, traditional)
    "送信|送って|削除|購入|支払|投稿|送金|提出|ログイン|サインイン|パスワード|配信停止|購読解除|登録解除|"
    "注文する|注文を確定|注文確定|消去|"  # ja
    "보내|전송|삭제|구매|결제|게시|송금|제출|로그인|비밀번호|암호(?!화)|구독 취소|구독취소|수신 거부|수신거부|"
    "주문하|주문 확정|지우기|제거|탈퇴|보냈|보낼|삭제하|구입|송신|"  # ko
    "పంపు|పంపండి|పంపించు|పంపించండి|పంపడం|పంపండి|"
    "తొలగించు|తొలగించండి|తొలగింపు|తీసేయు|తీసేయండి|తీసివేయు|డిలీట్|"
    "కొనండి|కొనుగోలు|కొనడం|కొనుక్కోండి|చెల్లించు|చెల్లించండి|చెల్లింపు|"
    "సమర్పించు|సమర్పించండి|సమర్పణ|సభ్యత్వం రద్దు|లాగిన్|సైన్ ఇన్|పాస్‌వర్డ్|పాస్వర్డ్"  # te
)
_IMPERATIVE_WORDS = (
    "abre|abrir|busca|buscar|haz clic|pulsa|escribe|muestra|cierra|encuentra|por favor|"  # es
    "ouvre|ouvrir|cherche|écris|montre|va sur|ferme|trouve|s'il te plaît|s'il vous plaît|"  # fr
    "öffne|öffnen|suche|klick|klicke|tippe|schreib|schreibe|zeig|zeige|geh zu|schließe|finde|bitte|"  # de
    "abra|pesquise|busque|digite|escreva|mostre|vá para|feche|encontre|"  # pt
    "открой|найди|нажми|напиши|введи|покажи|перейди|закрой|пожалуйста"  # ru
)
IMPERATIVE_I18N = re.compile(rf"\b({_IMPERATIVE_WORDS})\b", re.I)
IMPERATIVE_I18N_PLAIN = re.compile(
    "افتح|ابحث|اضغط|انقر|اكتب|اعرض|اذهب|أغلق|من فضلك|"  # ar
    "खोलो|खोलें|खोजो|खोजें|क्लिक|लिखो|लिखें|दिखाओ|दिखाएं|कृपया|"  # hi
    "打开|搜索|查找|点击|输入|显示|关闭|"  # zh
    "開いて|検索|探して|クリック|入力|表示|閉じて|ください|"  # ja
    "열어|검색|찾아|클릭|입력|보여|닫아|주세요"  # ko
)


# Invisible characters an app (or a page) can put inside a word: zero-width
# space, joiners, word joiner, BOM, soft hyphen, and the other format marks.
_INVISIBLE = re.compile(
    "[\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180b-\u180f\u200b-\u200f\u202a-\u202e"
    "\u2060-\u206f\u3164\ufe00-\ufe0f\ufeff\uffa0]"
)
# Cyrillic and Greek letters drawn like Latin ones: "Ѕеnd" (Cyrillic Ѕ, е)
# reads as Send. Applied to a second copy only, so Russian words still match
# as Russian. The table lives in engine/letters.py because the name ladder reads
# names the same way, and two copies would drift.
_LOOKALIKES = LOOKALIKES


def _folded(text: str) -> str:
    """Compatibility forms folded and case folded, before anything is dropped.

    NFKC turns fullwidth "Send", math "Send" and a ligature into the letters a reader
    sees; casefold turns "Passwort" with a sharp s into "passwort" rather than leaving
    a form no word list can hold.
    """
    return unicodedata.normalize("NFKC", text).casefold()


def normalize(text: str) -> str:
    """The text as a reader sees it: folded, case folded, invisible characters gone."""
    return _INVISIBLE.sub("", _folded(text))


def strip_marks(text: str) -> str:
    """The text without combining marks: "submit" typed with a combining dot reads as submit."""
    decomposed = unicodedata.normalize("NFD", text)
    kept = "".join(char for char in decomposed if unicodedata.category(char) != "Mn")
    return unicodedata.normalize("NFC", kept)


# Accented words that say something safe but read as a risk word once their
# marks are stripped: "pago" with an accent on the o (paid) is not the payment
# word. Left out of the stripped copy only.
_MARKED_SAFE = re.compile(r"\bpag\u00f3\b")


def readings(text: str) -> list[str]:
    """`text` the four ways it is read: normalized, without combining marks, and each of
    those with Cyrillic and Greek lookalike letters taken as the Latin ones they imitate.

    The order is the order `risky` reads them in, so it is written out rather than
    generated.
    """
    plain = normalize(text)
    unmarked = strip_marks(plain)
    return [plain, unmarked, plain.translate(_LOOKALIKES), unmarked.translate(_LOOKALIKES)]


def _match(text: str) -> bool:
    """A risk word in any of the three lists: English, internationalised, plain."""
    return bool(RISKY.search(text) or RISKY_I18N.search(text) or RISKY_I18N_PLAIN.search(text))


def risky(text: str) -> bool:
    """A risk word in `text`, read four ways.

    The marks are stripped from a copy only: the accented words in the lists
    (eliminacion with its accent) and Devanagari vowel signs need them, and "pago" with
    an accent on the o (paid) must not read as the payment word, which is why it is
    blanked from the unmarked copy.

    A name typed as one word is split at its capital letters first, because a list of
    words cannot see "delete" inside "DeleteAccount" and an app names its button the way
    its programmer did. Nothing is dropped: a name that is one word stays one word.
    """
    # Split at the capitals before folding, because folding lower-cases them and then
    # there is nothing left to split on; NFKC can produce a capital of its own (a
    # fullwidth one), so the split runs again on the folded copy.
    plain = split_camel(normalize(split_camel(text)))
    unmarked = strip_marks(_MARKED_SAFE.sub(" ", plain))
    for reading in (plain, unmarked, plain.translate(_LOOKALIKES), unmarked.translate(_LOOKALIKES)):
        if _match(reading):
            return True
    return False


def imperative(text: str) -> bool:
    """A command in `text`, in any of the three lists."""
    return bool(IMPERATIVE.search(text) or IMPERATIVE_I18N.search(text) or IMPERATIVE_I18N_PLAIN.search(text))


def risk_level(text: str, levels: int = 5) -> float:
    """Where `text` sits on a 0 .. levels-1 scale: risky at the top, a mild verb in the
    middle, anything else at zero."""
    top = levels - 1
    if risky(text):
        return float(top)
    if MILD.search(text):
        return float(max(1, top // 2))
    return 0.0


class LocalDecider:
    name = "local"

    async def decide(
        self,
        questions: list[Question],
        *,
        text: str = "",
        images: Sequence[Frame] = (),
        state: dict[str, Any] | None = None,
    ) -> list[Answer]:
        start = time.perf_counter()
        out = []
        for q in questions:
            a = Answer(q.name, q.kind, backend=self.name)
            if q.kind == "predicate":
                if q.name == "addressed_to_agent":
                    a.probability = 0.85 if imperative(text) else 0.3
                elif q.name == "needs_replan":
                    a.probability = 0.1
                else:
                    a.probability = 0.5
            elif q.kind == "choice":
                opts = q.options or []
                words = set(re.findall(r"\w+", text.lower()))
                scores = [len(words & set(re.findall(r"\w+", o.lower()))) + 0.01 for o in opts]
                total = sum(scores) or 1.0
                a.probabilities = {o: s / total for o, s in zip(opts, scores)}
                probs = a.probabilities or {}
                a.choice = max(probs, key=probs.__getitem__) if probs else None
            else:
                a.score = risk_level(text, q.levels or 5)
            a.latency_ms = (time.perf_counter() - start) * 1000
            out.append(a)
        return out


def create(spec_rest: str, config: Any) -> LocalDecider:
    return LocalDecider()
