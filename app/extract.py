"""Rules, not AI: rupee amounts and Hinglish dates. Rules are exact, free and easy to correct."""

import re
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
_SCALE = {
    "sau": 100,
    "सौ": 100,
    "hundred": 100,
    "k": 1e3,
    "hazaar": 1e3,
    "hazar": 1e3,
    "hajar": 1e3,
    "hajaar": 1e3,
    "हज़ार": 1e3,
    "हजार": 1e3,
    "thousand": 1e3,
    "lakhs": 1e5,
    "lakh": 1e5,
    "lac": 1e5,
    "लाख": 1e5,
    "crore": 1e7,
    "cr": 1e7,
    "करोड़": 1e7,
}
_SMALL = {
    "ek": 1,
    "do": 2,
    "teen": 3,
    "char": 4,
    "chaar": 4,
    "paanch": 5,
    "panch": 5,
    "chhe": 6,
    "che": 6,
    "saat": 7,
    "aath": 8,
    "nau": 9,
    "das": 10,
    "gyarah": 11,
    "barah": 12,
    "pandrah": 15,
    "bees": 20,
    "pachees": 25,
    "tees": 30,
    "chalis": 40,
    "pachas": 50,
    "pachaas": 50,
    "dhai": 2.5,
    "dhaai": 2.5,
    "dedh": 1.5,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "ten": 10,
    "एक": 1,
    "दो": 2,
    "तीन": 3,
    "चार": 4,
    "पाँच": 5,
    "पांच": 5,
    "ढाई": 2.5,
    "डेढ़": 1.5,
    "दस": 10,
}
_PART = {
    "saade": 0.5,
    "sadhe": 0.5,
    "sade": 0.5,
    "साढ़े": 0.5,
    "sava": 0.25,
    "sawa": 0.25,
    "सवा": 0.25,
    "paune": -0.25,
    "पौने": -0.25,
}


def _alt(d):
    return "|".join(sorted(map(re.escape, d), key=len, reverse=True))


_NUM = r"\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?"
_PIECE = rf"(?:(?:{_alt(_PART)})\s+)?(?:{_NUM}|(?:{_alt(_SMALL)})(?!\w))\s*(?:{_alt(_SCALE)})(?!\w)"
_CUR_B, _CUR_A = (
    r"(?:₹|(?<!\w)rs\.?|(?<!\w)inr)\s*",
    r"\s*(?:/-|(?:rs|rupees?|rupaye|rupay|rupaiya|rupe|रुपये|रुपए)(?!\w)|₹)",
)
_SPOKEN = re.compile(rf"(?<![\w.,])({_PIECE}(?:\s+{_PIECE})*(?:\s+\d{{1,3}}(?![\w,.]*\d))?)({_CUR_A})?", re.I)
_BEFORE = re.compile(rf"{_CUR_B}({_NUM})", re.I)
_AFTER = re.compile(rf"(?<![\d,.])({_NUM}){_CUR_A}", re.I)
_BARE = re.compile(r"(?<![\d,.:/-])(\d{1,3}(?:,\d{2,3})+|\d+)(?![\d:/-]|[.,]\d)")
_NOT_MONEY = re.compile(
    r"(?:order|bill|invoice|inv|id|no|number|ref|utr|txn|transaction|pin|flat|house|sector|room|a/c|account)\s*(?:id|no|number)?\s*[.:#-]*\s*$|#\s*$",
    re.I,
)


def _spoken(s):
    total = 0
    for m in re.finditer(
        rf"(?:({_alt(_PART)})\s+)?(?:({_NUM})|({_alt(_SMALL)}))(?:\s*({_alt(_SCALE)})(?!\w))?", s, re.I
    ):
        v = float(m[2].replace(",", "")) if m[2] else _SMALL[m[3].lower()]
        total += (v + _PART.get((m[1] or "").lower(), 0)) * _SCALE.get((m[4] or "").lower(), 1)
    return total


_UNIT = re.compile(
    r"\s*(?:g|gm|gms|grams?|kg|kilo|ml|l|litres?|liters?|pcs?|pieces?|packets?|pkts?|box(?:es)?|plates?|log|people|metres?|meters?|feet|ft|sq|km|days?|din|min|ग्राम|किलो|पीस|लोग|दिन)(?!\w)",
    re.I,
)


def amount(text, bare=False):
    """The one rupee amount in the text, or None if there is none or more than one ("500 x 3 = 1500" is for a person to read).

    `bare` also counts plain 3 to 6 digit numbers. Use it only for payment messages.
    """
    found, rest = set(), text

    def take(m, v):
        nonlocal rest
        found.add(int(round(v)))
        rest = rest[: m.start()] + " " * (m.end() - m.start()) + rest[m.end() :]

    for m in _SPOKEN.finditer(text):
        if _UNIT.match(text[m.end() :]):
            continue
        big = re.search(rf"\d\s*k(?!\w)|{_alt({k: 0 for k, v in _SCALE.items() if v >= 1e3 and k != 'k'})}", m[1], re.I)
        # "do sau" alone could be grams; it needs a rupee word, a rupee sign or a payment message
        if big or m[2] or bare or re.search(_CUR_B + "$", text[: m.start()], re.I):
            take(m, _spoken(m[1]))
    for rx in (_BEFORE, _AFTER):
        for m in rx.finditer(rest):
            take(m, float(m[1].replace(",", "")))
    if bare:
        for m in _BARE.finditer(rest):
            v = int(m[1].replace(",", ""))
            if 100 <= v < 10**6 and not _UNIT.match(rest[m.end() :]) and not _NOT_MONEY.search(rest[: m.start()]):
                found.add(v)
    found.discard(0)
    return found.pop() if len(found) == 1 else None


_DAYS = [
    ("monday", "mon", "somvar", "somwar", "सोमवार"),
    ("tuesday", "tue", "mangalvar", "mangalwar", "मंगलवार"),
    ("wednesday", "wed", "budhvar", "budhwar", "बुधवार"),
    ("thursday", "thu", "guruvar", "guruwar", "गुरुवार"),
    ("friday", "fri", "shukravar", "shukrawar", "शुक्रवार"),
    ("saturday", "sat", "shanivar", "shaniwar", "शनिवार"),
    ("sunday", "ravivar", "raviwar", "itvaar", "itwar", "रविवार"),
]
_WORDS = {
    "ek": 1,
    "do": 2,
    "teen": 3,
    "char": 4,
    "chaar": 4,
    "paanch": 5,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "एक": 1,
    "दो": 2,
    "तीन": 3,
    "a": 1,
}
_MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
_MONTH = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
# From the `holidays` Python package. Extend each year; an unknown festival simply gives no date.
FESTIVALS = {
    "holi": [(2027, 3, 23), (2028, 3, 11)],
    "eid": [(2027, 3, 10), (2028, 2, 27)],
    "ram navami": [(2027, 4, 15), (2028, 4, 3)],
    "janmashtami": [(2027, 8, 25), (2028, 8, 13)],
    "ganesh chaturthi": [(2027, 9, 4), (2028, 8, 23)],
    "dussehra": [(2027, 10, 9), (2028, 9, 27)],
    "diwali": [(2027, 10, 29), (2028, 10, 17)],
    "deepavali": [(2027, 10, 29), (2028, 10, 17)],
    "christmas": [(2027, 12, 25), (2028, 12, 25)],
    "new year": [(2027, 1, 1), (2028, 1, 1), (2029, 1, 1)],
    "होली": [(2027, 3, 23), (2028, 3, 11)],
    "दिवाली": [(2027, 10, 29), (2028, 10, 17)],
}


def _w(words, t):
    return re.search(r"(?<!\w)(?:" + "|".join(words) + r")(?!\w)", t)


def _in_n_days(t, now):
    """2 din baad, do hafte, but nothing about the past ("2 din pehle")."""
    n = r"(\d{1,3}|" + "|".join(_WORDS) + r")"
    if m := re.search(
        r"(?<!\w)"
        + n
        + r"\s*(din|days?|दिन|hafte|hafta|weeks?|हफ्ते|mahine|mahina|months?|महीने)(?!\w)(?!\s*(?:pehle|ago|before|se(?!\w)|पहले|से))",
        t,
    ):
        n = int(m[1]) if m[1].isdigit() else _WORDS[m[1]]
        u = m[2]
        return now + timedelta(days=n * (1 if u[0] in "dद" else 7 if u.startswith(("haft", "week", "हफ")) else 30))


def _on_a_date(t, now):
    """5 tarikh, 12th, 20 feb, month end, salary day."""
    if m := re.search(r"(?<![\w.])(\d{1,2})(?:st|nd|rd|th)?\s*(?:tarikh|tareekh|tarik|तारीख)", t) or re.search(
        r"(?<!\w)(?<!class )(?<!std )(\d{1,2})(?:st|nd|rd|th)(?!\w)(?!\s*(?:class|std|floor|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec))",
        t,
    ):
        return _dom(now, int(m[1]))
    if m := re.search(r"(?<!\w)(\d{1,2})(?:st|nd|rd|th)?\s+" + _MONTH + r"(?!\w)", t):
        try:
            d = now.replace(day=int(m[1]), month=_MONTHS.index(m[2][:3]) + 1)
            return d if d.date() >= now.date() else d.replace(year=d.year + 1)
        except ValueError:
            return None
    if _w(["month end", "end of the month", "end of month", "mahine ke end", "mahine ke aakhir", "महीने के आखिर"], t):
        return (now.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    if re.search(r"(?<!\w)(?:salary|payday|pagaar|tankhwah|सैलरी|तनख्वाह)(?!\w)", t) and re.search(
        r"baad|after|aane|aate|aayegi|milne|बाद|payday", t
    ):
        return _dom(now, 1)  # most salaries land by the 1st


def _soon(t, now):
    """parso, agle hafte, kal, weekend."""
    if _w(["parso", "parson", "day after tomorrow", "परसों"], t):
        return now + timedelta(days=2)
    if _w(["next week", "agle hafte", "agle week", "अगले हफ्ते", "अगले हफ़्ते"], t):
        return now + timedelta(days=7)
    if _w(["next month", "agle mahine", "agle month", "अगले महीने"], t):
        return now + timedelta(days=30)
    if _w(["kal", "tomorrow", "tmrw", "tmw", "कल"], t):
        return now + timedelta(days=1)
    if _w(["weekend"], t):
        return now + timedelta(days=(5 - now.weekday()) % 7 or 7)


def _on_a_day(t, now):
    """A weekday or a festival."""
    for k, names in enumerate(_DAYS):
        if _w(names, t):
            return now + timedelta(days=(k - now.weekday()) % 7 or 7)
    for name, dates in FESTIVALS.items():
        if _w([name], t):
            d = next((x for x in (datetime(*y, tzinfo=IST) for y in dates) if x.date() >= now.date()), None)
            return d + timedelta(days=1) if d and _w(["ke baad", "after", "के बाद"], t) else d


def _clock(t):
    """(hour, minute, was a time given?) Mornings at 10 unless they say otherwise."""
    for w, v in (("dhai", "2:30"), ("ढाई", "2:30"), ("dedh", "1:30"), ("डेढ़", "1:30")):
        t = re.sub(rf"(?<!\w){w}(?=\s*(?:baje|बजे))", v, t)
    t = re.sub(
        r"(?<!\w)(?:saade|sadhe|sade|साढ़े)\s+(\d{1,2}|" + _alt(_SMALL) + r")(?=\s*(?:baje|बजे))",
        lambda m: f"{int(m[1] if m[1].isdigit() else _SMALL[m[1]])}:30",
        t,
    )
    t = re.sub(
        r"(?<!\w)(" + _alt({k: 0 for k, v in _SMALL.items() if v == int(v)}) + r")(?=\s*(?:baje|बजे))",
        lambda m: str(_SMALL[m[1]]),
        t,
    )
    if m := re.search(r"(?<!\d)(\d{1,2})(?::(\d{2}))?\s*(am|pm|baje|बजे)(?!\w)", t):
        h = int(m[1])
        mn = int(m[2] or 0)
        if 1 <= h <= 12 and mn < 60:
            pm = m[3] == "pm" or (m[3] != "am" and (h < 8 or h == 12) and not _w(["subah", "morning", "सुबह"], t))
            if m[3] in ("baje", "बजे") and _w(["shaam", "raat", "evening", "night", "शाम", "रात"], t):
                pm = True
            return h % 12 + 12 * pm, mn, True
    if _w(["shaam", "sham", "evening", "शाम"], t):
        return 17, 0, True
    if _w(["dopahar", "afternoon", "दोपहर"], t):
        return 14, 0, True
    if _w(["raat", "tonight", "night", "रात"], t):
        return 20, 0, True
    return 10, 0, False


def when(text, now):
    """The next date a message points to, as a datetime in IST, or None. 'kal' is read as tomorrow."""
    t = text.lower()
    now = now.astimezone(IST)
    d = _in_n_days(t, now) or _on_a_date(t, now) or _soon(t, now) or _on_a_day(t, now)
    if d and re.search(r"(?<!\w)(?:se\s+(?:\w+\s+din\s+)?pehle|usse pehle|isse pehle|pehle hi|before|से पहले)(?!\w)", t):
        d -= timedelta(days=3)  # "before the wedding" is useless on the wedding day
        if d.date() <= now.date():
            return None
    hour, minute, timed = _clock(t)
    if d is None:
        if not (timed or _w(["aaj", "today", "आज"], t)):
            return None
        d = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if d <= now:
            d = (
                d + timedelta(days=1)
                if timed and not _w(["aaj", "today", "tonight", "आज"], t)
                else now + timedelta(hours=2)
            )
        return d
    return d.replace(hour=hour, minute=minute, second=0, microsecond=0)


def _dom(now, day):
    for k in range(3):
        y, m = now.year + (now.month - 1 + k) // 12, (now.month - 1 + k) % 12 + 1
        try:
            d = datetime(y, m, day, tzinfo=IST)
        except ValueError:
            continue
        if d.date() > now.date():
            return d
