"""Sinhala script → Singlish-style Latin letters (mirror of bot/src/lib/sinhala.ts — keep in sync;
bot/test/fixtures/normalize_cases.json checks the two agree).

So a search typed in English letters finds messages written in Sinhala script and the other way
round: both meet in the Singlish key. Loose on purpose — long and short vowels fold together.
"""
import unicodedata

CONS = {
    "ක": "k", "ඛ": "kh", "ග": "g", "ඝ": "gh", "ඞ": "ng", "ඟ": "ng",
    "ච": "ch", "ඡ": "ch", "ජ": "j", "ඣ": "jh", "ඤ": "gn", "ඥ": "gn", "ඦ": "nj",
    "ට": "t", "ඨ": "t", "ඩ": "d", "ඪ": "d", "ණ": "n", "ඬ": "nd",
    "ත": "th", "ථ": "th", "ද": "d", "ධ": "dh", "න": "n", "ඳ": "nd",
    "ප": "p", "ඵ": "ph", "බ": "b", "භ": "bh", "ම": "m", "ඹ": "mb",
    "ය": "y", "ර": "r", "ල": "l", "ව": "w", "ශ": "sh", "ෂ": "sh", "ස": "s", "හ": "h", "ළ": "l", "ෆ": "f",
}
VOWELS = {
    "අ": "a", "ආ": "a", "ඇ": "a", "ඈ": "a", "ඉ": "i", "ඊ": "i", "උ": "u", "ඌ": "u",
    "ඍ": "ru", "ඎ": "ru", "ඏ": "lu", "ඐ": "lu", "එ": "e", "ඒ": "e", "ඓ": "ai", "ඔ": "o", "ඕ": "o", "ඖ": "au",
}
SIGNS = {
    "ා": "a", "ැ": "a", "ෑ": "a", "ි": "i", "ී": "i", "ු": "u", "ූ": "u", "ෘ": "ru", "ෲ": "ru",
    "ෟ": "lu", "ෳ": "lu", "ෙ": "e", "ේ": "e", "ෛ": "ai", "ො": "o", "ෝ": "o", "ෞ": "au",
}
VIRAMA = "්"
OTHER = {"ං": "n", "ඃ": "h", "ඁ": "n"}


def romanize(text: str) -> str:
    chars = list(unicodedata.normalize("NFC", text).replace("‌", "").replace("‍", ""))
    out = []
    i = 0
    while i < len(chars):
        c = chars[i]
        nxt = chars[i + 1] if i + 1 < len(chars) else None
        if c in CONS:
            if nxt == VIRAMA:
                out.append(CONS[c]); i += 2; continue
            if nxt is not None and nxt in SIGNS:
                out.append(CONS[c] + SIGNS[nxt]); i += 2; continue
            out.append(CONS[c] + "a"); i += 1; continue
        if c in VOWELS:
            out.append(VOWELS[c])
        elif c in OTHER:
            out.append(OTHER[c])
        elif c in SIGNS or c == VIRAMA:
            pass
        else:
            out.append(c)
        i += 1
    return "".join(out)
