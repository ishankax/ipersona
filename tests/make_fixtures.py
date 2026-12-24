#!/usr/bin/env python3
"""Generate the synthetic fixtures used by the pipeline tests.

Everything this writes is INVENTED. There is no real chat data here: the names,
phone numbers, NIC numbers, addresses and bank numbers are made up for testing.

Run from the repo root:  python3 ipersona/tests/make_fixtures.py
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
FIX = os.path.join(HERE, "fixtures")

# The five byte values Windows-1252 leaves undefined. Real exporters fall back
# to the matching C1 control character, so we do the same: the mojibake we
# write is always recoverable by the inverse transform.
_CP1252_UNDEFINED = {0x81, 0x8D, 0x8F, 0x90, 0x9D}


def cp1252_compat(data: bytes) -> str:
    """Decode bytes as Windows-1252, falling back to Latin-1 for the five
    byte values cp1252 leaves undefined."""
    out = []
    for b in data:
        if b in _CP1252_UNDEFINED:
            out.append(chr(b))
        else:
            out.append(bytes([b]).decode("cp1252"))
    return "".join(out)


# --- fictional sensitive data, used only to prove redaction works -----------
FAKE_PHONE = "0771234567"
FAKE_NIC_OLD = "199003150678"
FAKE_NIC_NEW = "123456789V"
FAKE_OTP = "482913"
FAKE_ACCOUNT = "01123456789"
FAKE_EMAIL = "nuwan.perera@example.com"
FAKE_URL = "https://example.com/invoice/4821"
FAKE_ADDRESS = "No 42, Temple Lane, Colombo 05"


def whatsapp_android():
    """Android format: `12/31/24, 9:15 PM - Name: text` (US month-first)."""
    return "\n".join([
        "12/31/24, 9:12 PM - Nuwan Perera: Kamani kohedha? mama yanawa",
        "12/31/24, 9:13 PM - Kamani Silva: ahanna machan, enne thama",
        "12/31/24, 9:13 PM - Kamani Silva: mata දෙන්න ඕන",
        "12/31/24, 9:14 PM - Nuwan Perera: ඔයාගේ නම් කියන්නම්",
        "12/31/24, 9:15 PM - Kamani Silva: ඒක ලස්සනයි 😀",
        "12/31/24, 9:20 PM - Nuwan Perera: පස්සේ ගන්නම්",
        "12/31/24, 9:21 PM - Kamani Silva: ok",
        "",
        "12/31/24, 9:22 PM - Messages and calls are end-to-end encrypted.",
        "12/31/24, 9:23 PM - Kamani Silva created group \"Weekend Trip\"",
        "",
        "1/1/25, 8:00 AM - Nuwan Perera: good morning",
        "1/1/25, 8:02 AM - Kamani Silva: good morning machan",
        "1/1/25, 8:03 AM - Nuwan Perera: my number is 0771234567",
        "1/1/25, 8:04 AM - Kamani Silva: <Media omitted>",
        "1/1/25, 8:05 AM - Nuwan Perera: my NIC is 199003150678",
        "1/1/25, 8:06 AM - Kamani Silva: send me the code",
        "1/1/25, 8:07 AM - Nuwan Perera: 482913",
        "1/1/25, 8:08 AM - Kamani Silva: account no 01123456789",
        "1/1/25, 8:09 AM - Kamani Silva: mail me at nuwan.perera@example.com",
        "1/1/25, 8:10 AM - Kamani Silva: the invoice is at https://example.com/invoice/4821",
        "1/1/25, 8:11 AM - Kamani Silva: I live at No 42, Temple Lane, Colombo 05",
        "",
        "1/2/25, 10:00 PM - Kamani Silva: one more line",
        "this message has no timestamp prefix",
        "1/2/25, 10:01 PM - Kamani Silva: bye",
    ]) + "\n"


def whatsapp_ios():
    """iOS format: `[31/12/24, 21:15:03] Name: text` (day-first, 24h)."""
    return "\n".join([
        "[31/12/24, 21:15:03] Kamani Silva: ayubowan",
        "[31/12/24, 21:15:30] Kamani Silva: මේක දැන් කොහොමද",
        "[31/12/24, 21:16:00] Nuwan Perera: එහෙම නම් කරමු",
        "[31/12/24, 21:17:12] Kamani Silva: ahanna 😀",
        "[31/12/24, 21:18:00] Nuwan Perera: thorana",
        "[31/12/24, 21:19:00] Kamani Silva: ඔයා ලස්සනයි",
        "[02/01/25, 08:30:00] Kamani Silva: good morning",
        "[02/01/25, 08:31:00] Nuwan Perera: good morning kamani",
        "[02/01/25, 08:32:00] Kamani Silva: call me on 0771234567",
        "[02/01/25, 08:33:00] Nuwan Perera: my NIC 123456789V",
    ]) + "\n"


def whatsapp_group():
    """A group chat with 3+ participants (must be dropped unless --include-groups)."""
    return "\n".join([
        "12/31/24, 10:00 PM - Nuwan Perera: ayubowan machanla",
        "12/31/24, 10:01 PM - Kamani Silva: hi",
        "12/31/24, 10:02 PM - Rohan Fernando: hello everyone",
        "12/31/24, 10:03 PM - Chamara Dissanayake: machanla party tonight?",
        "12/31/24, 10:04 PM - Kamani Silva: එන්නම්",
        "12/31/24, 10:05 PM - Nuwan Perera: මමත් එන්නම්",
    ]) + "\n"


def whatsapp_long(who="Kamani Silva"):
    """A long one-to-one export spanning several months.

    Needed to exercise the windowing and the train/val/holdout split, which
    need more than 30 days of data and more than one correspondent. Each
    caller gets its own file, because a WhatsApp export is one conversation.
    """
    lines = []
    partner_lines = [
        (who, "machan kohedha?"),
        ("Nuwan Perera", "එන්න ඕන"),
        (who, "ඒක ලස්සනයි 😀"),
        ("Nuwan Perera", "thorana"),
        (who, "ow"),
        ("Nuwan Perera", "machan මේක කොහොමද"),
        (who, "kohedha machan"),
        ("Nuwan Perera", "එහෙම නම් කරමු"),
        (who, "party tonight?"),
        ("Nuwan Perera", "මමත් එන්නම්"),
        (who, "good night"),
        ("Nuwan Perera", "good night machan"),
    ]
    # 36 conversation blocks, one every 2 days: 05 Jan .. 28 Mar 2025.
    day = 0
    for block in range(36):
        for i, (speaker, text) in enumerate(partner_lines):
            hour = 9 + (i % 12)
            minute = (i * 7) % 60
            month = (day // 28) % 3 + 1
            dom = day % 28 + 1
            lines.append("{:02d}/{:02d}/25, {:02d}:{:02d} - {}: {}".format(
                dom, month, hour, minute, speaker, text))
            # A burst: the same sender again a few seconds later.
            if i % 3 == 0:
                lines.append("{:02d}/{:02d}/25, {:02d}:{:02d} - {}: {}".format(
                    dom, month, hour, (minute + 1) % 60, speaker, "ok"))
        day += 2
    return "\n".join(lines) + "\n"


def _messenger_file():
    """Facebook DYI `message_1.json` — newest-first, with mojibake text."""
    # Text deliberately written as mojibake: UTF-8 bytes read as latin-1/cp1252.
    # Meta's own export goes through Windows-1252, so the "smart quotes" bytes
    # come back as 'Ÿ' (U+0178) rather than the latin-1 control char U+009F.
    # Both spellings are covered here so the fixer is tested against each.
    def moj(s):
        return cp1252_compat(s.encode("utf-8"))

    def moj_latin1(s):
        return s.encode("utf-8").decode("latin-1")

    messages = [
        # Newest first, as Meta writes it.
        {"sender_name": "Kamani Silva", "timestamp_ms": 1735660800000,
         "content": moj("machan මේක කොහොමද 😀"), "type": "Generic"},
        {"sender_name": "Nuwan Perera", "timestamp_ms": 1735660740000,
         "content": moj("හොඳයි"), "type": "Generic"},
        {"sender_name": "Kamani Silva", "timestamp_ms": 1735660780000,
         "content": moj("ලස්සනයි"), "type": "Generic"},
        {"sender_name": "Nuwan Perera", "timestamp_ms": 1735660820000,
         "content": moj("thorana machan"), "type": "Generic"},
        # A reaction event (no real text) — must be dropped.
        {"sender_name": "Kamani Silva", "timestamp_ms": 1735660860000,
         "content": "Nuwan Perera reacted 👍 to your message.", "type": "Generic"},
        # A photo entry — kept as media_ref, no text.
        {"sender_name": "Nuwan Perera", "timestamp_ms": 1735660900000,
         "content": "", "type": "Generic",
         "photos": [{"uri": "photos/1700000001.jpg"}]},
        # A plain-ASCII message (must not be mangled by the mojibake fix).
        {"sender_name": "Kamani Silva", "timestamp_ms": 1735660940000,
         "content": "call me on 0771234567", "type": "Generic"},
        # The same mojibake damage spelled with plain latin-1 control chars.
        {"sender_name": "Kamani Silva", "timestamp_ms": 1735660960000,
         "content": moj_latin1("machan 👍"), "type": "Generic"},
        # Oldest.
        {"sender_name": "Nuwan Perera", "timestamp_ms": 1735660700000,
         "content": "hi kamani", "type": "Generic"},
    ]
    return {
        "participants": [{"name": "Kamani Silva"}, {"name": "Nuwan Perera"}],
        "messages": messages,
        "title": "Kamani Silva",
        "thread_path": "inbox/kamanisilva_123",
    }


def messenger_json():
    return json.dumps(_messenger_file(), ensure_ascii=False, indent=2) + "\n"


def messenger_e2ee():
    """The secure-storage (E2EE) shape: flat file, `senderName`/`text`."""
    def moj(s):
        return cp1252_compat(s.encode("utf-8"))

    return json.dumps({
        "participants": ["Nuwan Perera", "Rohan Fernando"],
        "threadName": "Rohan Fernando",
        "messages": [
            {"senderName": "Nuwan Perera", "text": moj("ආයුබෝවන්"),
             "timestamp": 1735661000000, "type": "Generic",
             "isUnsent": False, "media": [], "reactions": []},
            {"senderName": "Rohan Fernando", "text": "machan, enne wenna",
             "timestamp": 1735661040000, "type": "Generic",
             "isUnsent": False, "media": [], "reactions": []},
            {"senderName": "Nuwan Perera", "text": moj("ඕනෑ ඕනෑ"),
             "timestamp": 1735661080000, "type": "Generic",
             "isUnsent": False, "media": [], "reactions": []},
        ],
    }, ensure_ascii=False, indent=2) + "\n"


def sms_xml():
    """SMS Backup & Restore XML: type 1 = received, type 2 = sent."""
    return """<?xml version='1.0' encoding='UTF-8' standalone='yes' ?>
<smses count="10">
  <sms date="1735661100000" type="1" body="machan ඔයා කොහොමද" address="0779988776" read="1" />
  <sms date="1735661120000" type="2" body="එන්න ඕන" address="0779988776" read="1" />
  <sms date="1735661140000" type="2" body="ok" address="0779988776" read="1" />
  <sms date="1735661160000" type="1" body="call me on 0771234567" address="0779988776" read="1" />
  <sms date="1735661180000" type="2" body="my NIC 199003150678" address="0779988776" read="1" />
  <sms date="1735661200000" type="1" body="code 482913" address="0779988776" read="1" />
  <sms date="1735661220000" type="2" body="account 01123456789" address="0779988776" read="1" />
  <sms date="1735661240000" type="1" body="mail nuwan.perera@example.com" address="0779988776" read="1" />
  <sms date="1735661260000" type="1" body="address No 42, Temple Lane, Colombo 05" address="0779988776" read="1" />
  <sms date="1735661280000" type="2" body="invoice https://example.com/invoice/4821" address="0779988776" read="1" />
</smses>
"""


def singlish_variants():
    """Invented Singlish spelling variants, for the lexicon tests.

    Tab-separated, three columns:

    1. the invented variant set the row belongs to
    2. who wrote it: ``subject`` or ``other``
    3. the message

    Every row mixes three spellings of the same word, so a PMI
    co-occurrence miner has real signal to work with — that is what the
    Section B measurement said rules alone cannot do.

    Nothing here is real. No chat data, no personal data.
    """
    variants = {
        "kawada": ["kawada", "kewada", "kawda", "kwd", "kawadaa", "kawatha"],
        "mokada": ["mokada", "mokadha", "mkd", "mokadaa"],
        "ehenam": ["ehenam", "ehenm", "ehenama", "ehem"],
        "hari": ["hari", "harii", "hariii", "harrii"],
        "aiyo": ["aiyo", "aiyoo", "aiyooo"],
        "nangi": ["nangi", "nangee", "nange", "ngi"],
        "machan": ["machan", "machang", "mchn", "machaan"],
        "oyata": ["oyata", "oyaata", "oyta", "oyath"],
        "bn": ["bn", "bun", "bung", "bunn"],
    }
    # Filler messages with ordinary words. They raise the message count, which
    # is what PMI is normalised against, so a frequent word is not mistaken
    # for a variant of another frequent word. None of these words belongs to
    # a variant set.
    filler = [
        "ok", "good night", "party tonight", "thorana machan",
        "kohedha yamu", "ahanna kohoma", "puluwan hodama",
        "mata api", "wenna inne", "kiyala wadi", "lamai mey",
        "thawa yana", "gala bala", "da ne mata", "kawa wenna",
        "giya yanne", "ow kohedha", "thama mata", "api kawa",
    ]

    lines = [
        "# singlish_variants.txt - INVENTED Singlish spelling variants.",
        "#",
        "# Tab-separated, three columns:",
        "#   1. the invented variant set this row belongs to",
        "#   2. who wrote it: \"subject\" or \"other\"",
        "#   3. the message",
        "#",
        "# Every message mixes three spellings of the same word so a PMI",
        "# co-occurrence miner has signal. All the text is invented.",
        "",
    ]
    for name in sorted(variants):
        forms = variants[name]
        head = forms[0]
        for i in range(12):
            speaker = "subject" if i % 2 == 0 else "other"
            # Every message holds the head form plus two other spellings
            # from the set, rotating so each form co-occurs with the head
            # often enough for the PMI threshold.
            others = [forms[(i + k) % len(forms)] for k in range(1, 3)]
            trio = [head] + others
            lines.append("{}\t{}\t{}".format(name, speaker, " ".join(trio)))
    for i in range(40):
        speaker = "subject" if i % 2 == 0 else "other"
        text = filler[i % len(filler)]
        lines.append("filler\t{}\t{}".format(speaker, text))
    return "\n".join(lines) + "\n"


def langid_labels():
    """200 hand-labelled tokens for the word-level language tagger.

    Tab-separated: ``token<TAB>label``. The labels are the six the tagger
    emits: ``si-latin``, ``en``, ``si-script``, ``num``, ``emoji``, ``other``.

    The English and the romanized-Sinhala tokens are interleaved so the file
    does not group itself by label.

    Note the deliberate English lookalikes in the Singlish column (``me``,
    ``man``, ``one``, ``no``, ``ne``, ``eka``, ``mama``): the tagger must call
    them Sinhala, because that is how a Sinhala speaker writes them.
    """
    english = [
        "the", "is", "you", "to", "and", "in", "it", "that", "for",
        "on", "with", "are", "this", "have", "be", "at", "not", "but",
        "they", "he", "she", "will", "can", "would", "should", "could",
        "do", "does", "what", "when", "where", "who", "why", "how", "if",
        "my", "your", "our", "their", "us", "them", "party", "tonight",
        "good", "night", "morning", "call", "later", "thanks", "sorry",
        "yes", "hello", "bye", "tomorrow", "work", "home", "money", "food",
        "water", "car", "phone", "love", "want", "need", "come", "know",
        "think", "time", "day", "week", "nice", "great", "busy", "free",
        "meet", "send", "hear", "wait",
    ]
    singlish = [
        "mata", "me", "api", "ape", "oya", "oyata", "da", "ne", "eka",
        "mama", "nangi", "machan", "kohedha", "kohoma", "hari", "ahanna",
        "thorana", "yamu", "enne", "yanne", "wenna", "inne", "giya", "thama",
        "mehe", "balanawa", "kawa", "kiyala", "honda", "nadee", "kelle",
        "wadi", "wagah", "ithin", "para", "pani", "bath", "gaman", "mokada",
        "ehenam", "aiyo", "widihala", "kala", "ekka", "kola", "nomada",
        "puluwan", "hodama", "lamai", "mey", "thawa", "yana", "yanawa",
        "enna", "gala", "numba", "keli", "wenasa", "therunu", "gedara",
        "adara", "no", "one", "man",
        "kohomada", "kohamada", "kawada", "kewada", "apii", "supun",
        "sanduni", "nimali", "mataa", "gomaya", "yamuwa",
    ]
    sinhala_script = [
        "මම", "එන්න", "ඕන", "කොහොමද", "ලස්සනයි", "ඒක", "මේක",
        "කරමු", "එන්නම්", "මමත්", "නම්", "එය", "හොඳයි", "ඔයා",
        "ඔබ", "අපි", "මන්", "ඔයාගේ", "සේරියම්", "මේ", "ඒකේ",
        "කියන්න", "කියාගන්න",
    ]
    numbers = [
        "0", "1", "2", "3", "7", "12", "42", "100", "2026", "0771234567",
        "3.5", "99.9",
    ]
    emoji = [
        "😀", "👍", "😂", "🙏", "😅", "🔥", "💯", "😊",
    ]
    other = [
        "hello_world", "@nuwan", "www.example.com", "A1B2C3",
    ]

    buckets = [
        (english, "en"),
        (singlish, "si-latin"),
        (sinhala_script, "si-script"),
        (numbers, "num"),
        (emoji, "emoji"),
        (other, "other"),
    ]
    total = sum(len(toks) for toks, _ in buckets)
    assert total == 200, total

    # Round-robin over the buckets so the label cannot be predicted from the
    # position in the file.
    out = []
    idx = [0] * len(buckets)
    while len(out) < total:
        for b, (toks, label) in enumerate(buckets):
            if idx[b] < len(toks):
                out.append((toks[idx[b]], label))
                idx[b] += 1
    assert len(out) == 200, len(out)
    return "".join("{}\t{}\n".format(tok, label) for tok, label in out)


def write(name, content):
    path = os.path.join(FIX, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
    print("wrote", os.path.relpath(path, HERE))


def main():
    write("whatsapp_android.txt", whatsapp_android())
    write("whatsapp_ios.txt", whatsapp_ios())
    write("whatsapp_group.txt", whatsapp_group())
    write("whatsapp_long.txt", whatsapp_long("Kamani Silva"))
    write("whatsapp_long_rohan.txt", whatsapp_long("Rohan Fernando"))
    write("messenger/message_1.json", messenger_json())
    write("messenger_e2ee.json", messenger_e2ee())
    write("sms/sms-20241231.xml", sms_xml())
    write("singlish_variants.txt", singlish_variants())
    write("langid_labels.tsv", langid_labels())
    print("done")


if __name__ == "__main__":
    main()
