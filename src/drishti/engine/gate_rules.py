"""The safety gate's rule data: what counts as dangerous, and what never asks.

Regexes, word lists and key combinations, kept as data so the gate's logic can be
read without wading through them. Each list carries the reason it exists: a deny
pattern with no reason is one nobody dares change, and one nobody dares change rots.

Nothing here decides anything. gate.py does the deciding.
"""

from __future__ import annotations

import re

_SHELL = r"(?:(?:ba|z|da|k|a|c|tc|mk|ya)?sh|fish)\b"


_FETCH = r"\b(?:curl|wget)\b"


_WRAP = (
    r"(?:env|command|exec|nohup|xargs|busybox|nice|setsid|time|stdbuf|timeout|sudo|doas|"
    r"caffeinate|unbuffer)"
)


_PIPE = r"(?<!\|)(?<!\|\s)\|(?!\|)&?"


_TARGET = (
    rf"[({{]?\s*(?:(?:[\w./-]*/)?{_WRAP}\b[^|;&()\r\n]*?\s)?"
    rf"(?:(?:[\w./-]*/)?{_SHELL}|\$\{{?SHELL\b)"
)


_OPEN = r"(?:\$\(|<\(|(?<![\w\]])=\(|`)"


_STARTER = rf"(?:\b{_SHELL}|\beval\b|\bsource\b|(?:^|(?<=[\s;&|(]))\.(?=\s))"


_BETWEEN = (
    rf"(?:(?!{_OPEN}|{_STARTER})[^;&|\r\n]"
    r"|(?:\$\(|<\(|(?<![\w\]])=\()[^)]*+\)|`[^`]*+`)*?"
)


_REMOTE_SCRIPT = (
    rf"{_FETCH}(?:(?!{_FETCH})[^\r\n])*?(?:{_PIPE}|>\()\s*{_TARGET}"
    rf"|{_STARTER}{_BETWEEN}{_OPEN}[^)`]*?{_FETCH}"
)


DENY_TEXT = re.compile(
    r"(rm\s+-[a-z]*r[a-z]*f|rm\s+-[a-z]*f[a-z]*r|\bsudo\b|\bmkfs\b|\bdd\s+if=|:\(\)\s*\{|"
    rf"{_REMOTE_SCRIPT}|\bdiskutil\s+erase|csrutil\s+disable)",
    re.I | re.M,
)


WINDOWS_DENY_TEXT = re.compile(
    r"""(?:^|[;&|({'\r\n"]|\b(?:cmd|powershell|pwsh)(?:\.exe)?\s+(?:[/-]\w+\s+)*)\s*
        @?(?:(?:[a-z]:)?[\\/\w.-]*[\\/])?
        (?:
            (?:del|erase|rd|rmdir|deltree|diskpart|shutdown|taskkill|bcdedit|cipher\s+/w|
               remove-item|ri|rm|clear-disk|initialize-disk|format-volume|remove-partition|
               remove-volume|stop-computer|restart-computer|stop-process|invoke-expression|iex)
               (?:\.exe)?(?=[\s/;"'&|,]|$)
          | format(?:\.com|\.exe)?\s+(?:[a-z]:|/)
          | sc(?:\.exe)?\s+delete\b
          | reg(?:\.exe)?\s+(?:delete|import|restore)\b
          | vssadmin(?:\.exe)?\s+delete\b
          | (?:powershell|pwsh)(?:\.exe)?\s+(?:-\w+\s+)*-e(?:nc(?:odedcommand)?)?\s
        )""",
    re.I | re.X,
)


# Chords that close what the person is working in. The keys are not the reason: `ctrl+W`
# closes a tab in a browser and a window in other apps, and `alt+F4` closes a window, and
# what makes either dangerous is that unsaved work is inside whatever goes. So the
# question is about the closing, not about the chord that asked for it.
# The keys are the normalised names, not the ones a person types: `keys.ALIASES` maps
# `alt` to `option`, so an entry spelled `alt` never matches a chord that was pressed. That
# is why the entry is `option` and there is only one of it. A chord that closes nothing is
# not on the list at all: an ask about a harmless key is a false alarm, and false alarms
# are how the real one gets clicked through.
CLOSE_COMBOS = [
    {"option", "f4"},
    {"control", "f4"},
    {"control", "shift", "f4"},
    {"control", "w"},
    {"cmd", "w"},
]


WINDOWS_CONFIRM_COMBOS = [{"shift", "forwarddelete"}]


CONFIRM_COMBOS = [
    {"cmd", "delete"},
    {"cmd", "shift", "delete"},
    {"cmd", "option", "delete"},
]


SEND_COMBOS = [{"cmd", "return"}, {"cmd", "shift", "d"}]


WINDOWS_SEND_COMBOS = [{"control", "return"}, {"option", "s"}]


# Every spelling that reaches one of the two delete keys: the one that rubs out
# backwards and the one labelled Delete. Deliberately NOT `keys.ALIASES`: that map is
# how the gate reads a line, and `act/windows.py` is what the executor presses, and
# collapsing the two would press the wrong key (measured: 0x08 for the backward one,
# 0x2E for the forward one). This set answers a different question - what consequence
# does the line have - and both keys delete, so both ask whatever they are called.
# `tests/test_the_delete_spellings_ask.py` holds the set, the two maps and the reason
# they stay apart.
DESTRUCTIVE_KEYS = frozenset({"backspace", "delete", "del", "forwarddelete", "bksp", "fwddelete"})


FOCUS_KEYS = {"return", "space"}


SAFE_KEYS = {"up", "down", "left", "right", "tab", "escape", "pageup", "pagedown", "home", "end"}


LINE_BREAKS = frozenset("\n\r\x03\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029")


MODIFIER_KEYS = {"cmd", "control", "option", "shift", "fn"}
CHORD_MODIFIERS = {"cmd", "control", "option"}


SAFE_COMBOS = [
    {"cmd", "l"},
    {"cmd", "t"},
    {"cmd", "f"},
    {"cmd", "c"},
    {"cmd", "a"},
    {"cmd", "z"},
    {"cmd", "space"},
    {"cmd", "tab"},
    {"cmd", "shift", "t"},
    {"cmd", "r"},
    {"cmd", "["},
    {"cmd", "]"},
    {"cmd", "="},
    {"cmd", "+"},
    {"cmd", "-"},
    {"shift", "tab"},
    {"cmd", "shift", "tab"},
    {"control", "tab"},
    {"control", "shift", "tab"},
]


WINDOWS_SAFE_COMBOS = [{"control", key} for key in ("l", "t", "f", "c", "a", "z", "r", "tab", "=", "+", "-")] + [
    {"shift", "tab"},
    {"option", "tab"},
    {"control", "shift", "tab"},
    {"control", "shift", "t"},
]


CHECK_VERBS = {"click", "double", "drag", "type", "press", "el_press", "el_type", "open"}


TEXT_VERBS = {"type", "el_type"}


FAST_INPUT_ROLES = {"AXTextField", "AXSearchField"}


FAST_VERBS = {"el_press", "el_type"}


AX_FOCUS_FAILED = "ax_focus_failed"


_SENSITIVE_LATIN = (
    # password, user name, sign-in, email, account
    "pass|pwd|kennw|wachtw|hasł|hasl|contrase|senha|mot de passe|mdp|parola|"
    "user|benutzer|utilisateur|usuari|utilizador|utente|gebruiker|użytkown|uzytkown|nutzer|"
    "login|log in|logon|sign in|signin|anmeld|einlogg|identifiant|connexion|inloggen|accedi|"
    "mail|courriel|correo|account|konto|compte|cuenta|conta|conto|rekening|"
    # card, card security code, bank
    "card|karte|karten|carte|tarjeta|cartão|cartao|carta|kaart|karta|karty|"
    "cvv|cvc|csc|cvn|cid|cryptogramme|prüfziffer|pruefziffer|iban|swift|routing|sort code|bank|"
    # codes: OTP, verification, security
    "code|codice|código|codigo|kod|otp|one-time|one time|einmal|"
    "verif|bestätig|bestatig|vérif|weryfik|controll|"
    "secur|sécur|segur|sicher|sicur|beveilig|bezpiecz|"
    "token|secret|geheim|segredo|secreto|private|privat|privé|privad|"
    # crypto wallet recovery
    "seed|recover|recuper|récupér|wiederherst|herstel|odzysk|ripristin|phrase|mnemonic|wallet|"
    # card expiry and holder
    "expir|ablauf|gültig|gultig|verval|vencim|caducid|validade|scadenz|ważno|wazno|"
    "valid thru|valid until|mm/yy|mm / yy|mm/aa|mm/jj|"
    "holder|inhaber|titulaire|titular|titolare|kaarthouder|posiadacz|"
    # digit and OTP-style boxes
    "digit|ziffer|chiffre|dígito|digito|cifra|cijfer|cyfr|"
    # phone, address, identity, numbers
    "phone|telefon|téléphone|teléfono|telefone|telefoon|mobil|handy|cell|"
    "address|adress|adresse|direcci|endereç|endereco|indirizz|adres|"
    "birth|geburt|naissance|nacimiento|nascimento|urodz|"
    "passport|passeport|pasaporte|reisepass|paszport|"
    "social security|ssn|steuer|fiscal|tax|nif|cpf|dni|pesel|"
    "number|nummer|numéro|número|numero|numer|"
    # payment
    "credit|crédit|crédito|kredit|debit|débit|billing|payment|zahlung|paiement|pago|pagamento|pagament|płatn|platn|"
    "auth|2fa|mfa|two-factor|two factor|"
    # more Latin-script languages: password (es clave, tr şifre, id sandi,
    # sv lösenord, fi salasana, cs/sk heslo, hu jelszó, vi mật khẩu), card
    # (tr kart, id kartu, vi thẻ), German bank code (BLZ), security
    # questions (maiden name, answer, respuesta, Antwort, réponse)
    "clave|sifre|şifre|sandi|losenord|lösenord|salasana|heslo|jelsz|mat khau|mật khẩu|"
    "kart|kartu|thẻ|blz|maiden|answer|respuesta|antwort|reponse|réponse"
)


_SENSITIVE_OTHER = (
    # ru
    "карт|код|пароль|парол|пин|пошт|пользоват|логин|учетн|учётн|почт|счет|счёт|банк|телефон|адрес|номер|"
    "подтвержд|провер|безопасн|срок|действ|держател|владел|восстанов|фраз|секрет|ключ|оплат|платеж|платёж|"
    # ar
    "بطاق|رمز|كود|كلمة المرور|كلمة السر|مستخدم|حساب|بريد|هاتف|جوال|عنوان|رقم|تحقق|أمان|امان|انتهاء|"
    "صلاحية|حامل|سري|استرداد|استعادة|عبارة|مفتاح|دفع|"
    # hi
    "कार्ड|कोड|पासवर्ड|उपयोगकर्ता|यूज़र|यूजर|पिन|खाता|ईमेल|फ़ोन|फोन|मोबाइल|पता|नंबर|संख्या|सत्यापन|"
    "सुरक्षा|समाप्ति|धारक|ओटीपी|पुनर्प्राप्ति|वाक्यांश|"
    # zh (simplified, traditional)
    "卡|码|碼|密|用户|用戶|帐|账|帳|户|戶|邮|郵|电话|電話|手机|手機|地址|号|號|验证|驗證|安全|"
    "有效期|持卡|助记|助記|恢复|恢復|私钥|私鑰|支付|"
    # ja
    "カード|コード|パスワード|ユーザ|暗証|口座|メール|携帯|住所|番号|認証|確認|セキュリティ|有効期限|"
    "名義|秘密|復元|リカバリ|シード|フレーズ|"
    # ko
    "카드|코드|비밀번호|암호|사용자|아이디|계좌|이메일|메일|전화|휴대|주소|번호|인증|확인|보안|유효|만료|"
    "소유자|명의|복구|시드|문구|비밀|"
    # te: the language this product is for, so the list it reads is the one its own
    # person reads. Words, not fragments: "కార్డ్" (card) and "పిన్" (PIN) are the
    # names a Telugu app gives those fields.
    "కార్డ్|కోడ్|పాస్‌వర్డ్|పాస్వర్డ్|పిన్|ఖాతా|ఈమెయిల్|ఫోన్|మొబైల్|చిరునామా|నంబర్|సంఖ్య|"
    "ధృవీకరణ|నిర్ధారణ|భద్రత|గడువు|ఓటీపీ|పునరుద్ధరణ|బ్యాంక్|చెల్లింపు|రహస్య|వ్యక్తిగత"
)


SENSITIVE_FIELD = re.compile(rf"{_SENSITIVE_LATIN}|{_SENSITIVE_OTHER}|\b(pin|key|keys|id|ids|dob|otp)\b")


# The scripts this build reads a field name in. Two readers use it: the fast path
# (`safety.fast_name_ok`) will not type into a field named in a script that is not here,
# and the credential check (`protected.credential_reason`) treats such a field as one it
# cannot name. Both fail closed: a script the lists do not cover is a name nobody can
# clear, and a field nobody can clear is not one to type a secret into.
KNOWN_SCRIPTS = ("LATIN", "CYRILLIC", "ARABIC", "DEVANAGARI", "TELUGU", "CJK", "HIRAGANA", "KATAKANA", "HANGUL")
