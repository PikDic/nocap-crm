"""What a message means for a customer. Pure functions: they take a contact and return what should change."""

import re
from datetime import datetime

from . import extract
from .brain import Rules
from .extract import IST
from .words import DAY, day_end, nice, rupees

STOP = re.compile(
    r"(?i)\b(?:unsubscribe|stop|(?:don'?t|do not|stop|please stop) (?:message|messaging|text|send|sending)\w*|(?:message|msg) (?:mat|na) (?:karo|kar|bhejo|bhejna)|number (?:hata|delete|remove)\w*|remove (?:me|my number)|spam)\b|मैसेज (?:मत|न) (?:कर|भेज)"
)

# A payment only counts when the words say it is finished
PAID = re.compile(
    r"(?i)\b(?:done|paid|sent|cleared|successful|complete[d]?|transferred|deposited|utr|txn|transaction id|(?:did|made) the \w+|(?:ka?r|bh?ej|daal|dal|bhar|de|jama ka?r) ?(?:di|diy[ae]|dia|de|dy[ae])|chuk[aei]\w*|bhej[aei]|kiy[ae] (?:hai|the|tha|h)|ho g[ay]+[aiy]?a?)\b|(?:कर|भेज|डाल|दे|भर) ?(?:दिया|दिए|दी)|हो गया|✅"
)
UNPAID = re.compile(
    r"(?i)\b(?:atak\w*|stuck|fail\w*|pending|declined?|mat|reminder|(?:nahi|nhi|nai) (?:ho|hu|kiya|kar|ja|gay)\w*|not (?:going|done|sent|paid)|unable|hone ke baad|(?:diya|diye|dia|di|de|ho|gaya|gayi|gaye|kiya|kiye|ka?r|dia|bh?ej|chuka|chuke|done) (?:hi )?(?:ja+y?e+n?g\w*|hog[aie]|hong[ei])|done ka?r (?:d[ue]n?g\w*)|done by (?:\w+ )?(?:morning|noon|afternoon|evening|night|tonight|tomorrow|today|eod|\w+day|kal|shaam|raat)|(?:karke|kar ke|karne ke baad) bata\w*|will (?:be|pay|send|transfer|do))\b|(?:जा(?:ए|ये|एँ|एं|यें)ग|होग|होंग)|नहीं (?:हो|हु|कर|जा)|अटक|फेल"
)
# "bhej diya" is a payment only when money is what was sent
MONEY = re.compile(
    r"(?i)\b(?:pay\w*|pyme?n?t|paid|money|kist|rent|token|card|instal+ments?|ha[zj]a+r|lakhs?|pais[ae]|rs|rupees?|rupay\w*|amount|advance|balance|baki|baaki|bakaya|fees?|bills?|invoice|emi|upi|g ?pay|google ?pay|phone ?pe|paytm|bhim|neft|imps|rtgs|bank|cash|che(?:que|ck)|account|acc?t|transfer\w*|transaction|txn|utr|ref|deposit\w*|credited|udha+r|dues?|khata|hisa+b)\b|₹|पैस|भुगतान|पेमेंट|रुप|एडवांस|बाक|बिल|फीस|खाते|कैश"
)
AMOUNT = re.compile(r"(?<!\d)\d{3,6}(?!\d)|\b\d+(?:\.\d+)?k\b", re.I)
A_THING = re.compile(
    r"(?i)\b(?:address|pata|pin ?code|photos?|pics?|video|location|design|list|number|parcel|courier|size|form|file|mail)\b|पता|फोटो"
)
PRAISE = re.compile(
    r"(?i)\b(?:ac+h+[aie]|badhiya|badiya|mast|zabardast|shandaa?r|good|nice|great|excellent|awesome|amazing|lovely|loved|perfect|superb|happy)\b|अच्छ[ाेी]|बढ़िया|शानदार"
)
# Praise overrules the model only when nothing else is said: "good morning, my order arrived torn" is still a complaint
PLAIN = set(
    """quality packing packaging service kaam work fitting finishing taste product item design colour color delivery stitching silai kapda
    hai h hain he tha thi the is was are it its the a an and aur hi bhi to na ji so very bahut bohot bahot boht ekdum bilkul really too sach me mein
    aap aapki aapka aapke aapne ap apki apka your you ki ka ke kiya kiye ki banaya banayi diya di laga lagi lage mila mili
    bhai bhaiya bhaiyya didi sir madam mam ma'am thanks thank thankyou dhanyavad shukriya
    है हैं था थी थे बहुत काम क्वालिटी पैकिंग सर्विस आपकी आपका आपके आपने किया की का के बनाया बनाई लगा लगी भैया भाई दीदी सर जी धन्यवाद और भी ही""".split()
)
ASKING = re.compile(
    r"(?i)^\s*(?:kya|did|has|have you|is|क्या)\b.*(?:ho gay|hua|received?|mil[ai]|went through|हो गया|मिला)|(?:ho gay[ai]|hua|mil[ai]) (?:kya|na)\s*\?*$|\b(?:done|paid|ho gay[ai])\s*\?+\s*$"
)
MINE = re.compile(r"(?i)\b(?:maine|i|sent|bhej\w*|kar di\w*|kiya)\b|मैंने|भेज")
OVERDUE = re.compile(
    r"(?i)\b(?:abhi|ab|aaj|kal) tak (?:\w+ ){0,3}(?:nahi|nhi|nai)\b|still (?:not|haven'?t|waiting)|not (?:yet )?(?:received|arrived|delivered)|(?:nahi|nhi) (?:aaya|aayi|mila|mili)\b|\b(?:itna|itni|bahut|so) (?:late|der)\b|तक .{0,30}नहीं|(?:इतनी|बहुत) देर"
)
MONEY_BACK = re.compile(
    r"(?i)\bmoney back\b|\brefund\b|\b(?:paisa|paise|payment|advance)\b.{0,15}\b(?:wapas|vapas|wapis|return)\b|(?:पैसे|पैसा).{0,15}(?:वापस|वापिस)|रिफंड"
)
SETTLED = re.compile(
    r"(?i)\b(?:aa ?ga[yi]\w*|mil ?ga[yi]\w*|received|got|thanks?|policy|hota hai|milta hai)\b|मिल गय|आ गय"
)
JUST_OK = re.compile(
    r"(?i)^\W*(?:(?:ok+|okay|k|ji|haan|ha|theek|thik|hai|h|hmm+|acha|accha|sure|noted|sir|mam|bhai|bhaiya)\W*)+$|^\W*(?:ठीक है|हाँ|जी|अच्छा)[\s\W]*(?:जी)?\W*$|^[👍🙏\s]+$"
)


LIKELY = 0.7


def only_praise(text):
    rest, found = PRAISE.subn(" ", text)
    return found > 0 and all(w in PLAIN for w in re.findall(r"[a-z0-9'\u0900-\u097f]+", rest.lower()))


def settle(text, label, conf, threshold):
    """Second look at the model's answer where a mistake costs the owner most: false payments and missed complaints."""
    sure = label is not None and conf >= threshold
    certain = max(threshold, 0.9)
    # Asking for money back is always a problem, however sure the model is of something else
    if MONEY_BACK.search(text) and not SETTLED.search(text):
        return "problem", max(threshold, 0.95)
    if label == "payment":
        if UNPAID.search(text):
            return ("problem", conf) if re.search(r"(?i)atak|stuck|fail|declin|अटक|फेल", text) else (None, 0.0)
        if not (MONEY.search(text) or (AMOUNT.search(text) and not A_THING.search(text))):
            return None, 0.0
        if not PAID.search(text) or (ASKING.search(text) and not MINE.search(text)):
            return None, 0.0
        if conf >= LIKELY:  # the model leans that way and the words say it is finished
            return label, max(conf, threshold)
    # "Where is it" is a question; "still not here" is an unhappy customer, and must not vanish after one "ok ji"
    if (label == "status" or not sure) and OVERDUE.search(text):
        return "problem", certain
    # "quality achi hai bahut" is not a complaint, whatever the model thinks
    if label == "problem" and only_praise(text):
        return None, 0.0
    # A complaint overlooked costs more than one flag too many, so here a lean is enough
    if not sure and ((label == "problem" and conf >= LIKELY) or Rules().one(text)[0] == "problem"):
        return "problem", certain
    return label, conf


def consequences(c, text, label, ts):
    """What one understood customer message changes: (fields, reason in words)."""
    fields, why = {}, []
    stage = c["stage"]
    if label in ("enquiry", "price") and stage == "lost":
        fields["stage"] = "talking"
        why.append("Asking again")
    if label == "order" and stage != "order":
        fields["stage"] = "order"
        why.append("Wants to order")
        if stage in ("paid", "lost"):
            fields["amount"] = None
        price = extract.amount(text)  # only with ₹, rs or the like; a bare number may be a size or a quantity
        if price and (not c["amount"] or stage in ("paid", "lost")):
            fields["amount"] = price
    if label == "payment":
        amount = extract.amount(text, bare=True)
        fields["says_paid"] = 1
        why.append("Says they paid" + (f" {rupees(amount)}" if amount else ""))
        fields["claimed"] = amount  # what they say they sent; never the price of an order
        # Someone who owes money may be settling the old bill, which says nothing about what they are asking for now
        if stage in ("new", "talking", "lost") and c.get("due", 0) <= 0:
            fields["stage"] = "order"
    # A promise to come back is settled once they order, pay or say no. A date a teammate picked (no note) stays.
    if label in ("order", "payment", "not_interested"):
        if c["remind_note"]:
            fields.update(remind_at=None, remind_note=None)
        if c["needs_date"]:
            fields["needs_date"] = 0
    if label == "problem":
        fields["problem"] = 1
        why.append("Has a problem")
    if label == "not_interested" and stage in ("new", "talking"):
        fields["stage"] = "lost"
        why.append("Not interested")
    if label == "later":
        # Counted from the day they wrote it, not from today
        date = extract.when(text, datetime.fromtimestamp(ts, IST))
        if date:
            fields.update(remind_at=date.timestamp(), remind_note="auto", needs_date=0)
            why.append(f"Will decide later, follow up {nice(date.timestamp())}")
        elif not c["remind_at"]:
            fields["needs_date"] = 1
            why.append("Will decide later, no date given")
    return fields, ", ".join(why) or "Updated"


def closes_the_loop(c, body, label, ts):
    """True if an understood message needs no answer from us."""
    if not c["last_out"]:
        return False
    settled_later = label == "later"
    asks_something = "?" in body or re.search(r"(?i)\b(call|phone|hi|hello|hey)\b|फोन", body)
    quick_thanks = label == "chat" and ts - c["last_out"] < 2 * DAY and not asks_something
    return settled_later or quick_thanks


def after_incoming(c, m, label, sure):
    """Book-keeping for a message from the customer."""
    up = {}
    if m["ts"] >= (c["last_in"] or 0):
        up["last_in"] = m["ts"]
    if m["ts"] >= max(c["last_in"] or 0, c["last_out"] or 0):
        if not (sure and closes_the_loop(c, m["body"], label, m["ts"])):
            up["needs_reply"] = 1
        if not (sure and label == "chat" and c["ask"]):
            up.update(ask=m["body"][:140], ask_label=label if sure else None)
    if STOP.search(m["body"]):
        up["stop"] = 1  # no more offers or nudges for them
    return up


def after_outgoing(c, m):
    """Book-keeping for a message from us."""
    up = {}
    if m["ts"] >= (c["last_out"] or 0):
        up["last_out"] = m["ts"]
    if m["ts"] >= (c["last_in"] or 0):
        # A bare "ok" to something we couldn't read may be hiding a complaint: keep it on the list
        unread = c["needs_reply"] and c["ask"] and not c["ask_label"]
        up["needs_reply"] = int(bool(unread and JUST_OK.match(m["body"])))
    if c["stage"] == "new":
        up["stage"] = "talking"
    if m.get("member_id") and not c["owner_id"]:
        up["owner_id"] = m["member_id"]  # whoever replies first looks after them
    if c["remind_at"] and c["remind_at"] <= day_end(m["ts"]):
        up.update(remind_at=None, remind_note=None)
    return up
