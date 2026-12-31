"""The home screen: who to message today, why, and a first line to send."""

import re
from collections import namedtuple

from .words import DAY, day_end, first_name, nice, rupees

QUIET_AFTER = 3 * DAY
QUIET_UNTIL = 14 * DAY
QUIET_TRIES = 3  # days we wrote without an answer, first reply included
NUDGES_A_DAY = 3
NUDGES = ("owes", "again", "quiet")  # nice to do, so only a few a day; best chances first

Reason = namedtuple("Reason", "rank name why")

HINGLISH = r"\b(hai|h|ka|ki|ke|kya|kitna|kitne|nahi|nhi|kar|karo|chahiye|bhej|bhai|bhaiya|ji|kal|baad|mujhe|aap|hu|batao|milega|diya|wala|se|ko)\b"
DRAFTS = dict(  # reason or label: (English, Hinglish)
    paid=(
        "Hi {n}, checking your payment now, I'll confirm in a few minutes.",
        "Hi {n}, payment check kar rahe hain, thodi der mein confirm karte hain.",
    ),
    problem=(
        "Hi {n}, sorry about this. Can you send a photo? We'll sort it out.",
        "Hi {n}, sorry, aapko pareshani hui. Ek photo bhej dijiye, hum theek karwate hain.",
    ),
    due=(
        "Hi {n}, checking in as promised. Would you like to go ahead?",
        "Hi {n}, aapne baad mein baat karne ko kaha tha. Aage badhein?",
    ),
    owes=(
        "Hi {n}, a small reminder: {{due}} is still due. You can pay by UPI to {{upi}}. Thank you!",
        "Hi {n}, chhota sa reminder: {{due}} baaki hai. UPI {{upi}} pe bhej dijiye. Thank you!",
    ),
    again=(
        "Hi {n}, it's about time for your usual order. Shall I get it ready?",
        "Hi {n} ji, aapka regular order ka time ho gaya. Bhej dun?",
    ),
    quiet=("Hi {n}, just checking, do you still need this?", "Hi {n}, bas pooch rahe the, kya aapko abhi bhi chahiye?"),
    no=("No problem, {n}. Message us any time.", "Koi baat nahi {n} ji. Jab bhi zarurat ho, message kar dijiye."),
    date=("No rush, {n}. When should I check back with you?", "Koi jaldi nahi {n} ji. Kab message karun aapko?"),
    price=("Hi {n}, the price is ₹[amount].", "Hi {n}, iska price ₹[amount] hai."),
    order=(
        "Thanks {n}! Confirming your order: [items], ₹[amount].",
        "Thank you {n} ji! Aapka order confirm hai: [items], ₹[amount].",
    ),
    status=("Hi {n}, it will be ready by [day].", "Hi {n}, [day] tak ho jayega."),
    enquiry=("Hi {n}, yes, [answer]. Shall I send photos?", "Hi {n}, haan ji, [answer]. Photos bhejun?"),
    reply=(
        "Hi {n}, thanks for your message. How can I help?",
        "Hi {n}, message ke liye thank you. Bataiye kaise help karun?",
    ),
)


def reason_for(c, now, tries=0, nudge=None):
    """The most urgent reason to message this person now, or None.

    `tries` is on how many days we wrote since they last did; `nudge` is a (name, why) from the khata.
    """
    last_in, last_out = c["last_in"] or 0, c["last_out"] or 0
    if c["says_paid"]:
        return Reason(0, "paid", "Says they paid. Check your account first.")
    if c["problem"]:
        return Reason(1, "problem", "Has a problem")
    if c["needs_reply"]:
        if c["stage"] == "lost" and c["ask_label"] == "not_interested":
            fresh = now - last_in <= 2 * DAY
            return Reason(6, "no", "Said no thanks. Check that I read it right") if fresh else None
        if last_out >= last_in:
            return Reason(2, "reply", "Not sure what they meant. Please check")
        return Reason(2, "reply", "Waiting for your reply")
    if c["remind_at"] and c["remind_at"] <= day_end(now):
        overdue = c["remind_at"] <= now - DAY
        return Reason(3, "due", f"Follow-up was due {nice(c['remind_at'])}" if overdue else "Follow up today")
    if c["needs_date"]:
        return Reason(4, "date", "Will decide later. When should you check back?")
    silence = now - max(last_in, last_out)
    if c["stop"] or c["remind_at"] or silence <= QUIET_AFTER or tries >= QUIET_TRIES:
        return None
    if nudge:
        return Reason(5, *nudge)
    if c["stage"] in ("talking", "order") and last_out >= last_in and silence < QUIET_UNTIL:
        return Reason(5, "quiet", f"Quiet for {int(silence // DAY)} days")
    return None


def _best_chance(c):
    return (
        NUDGES.index(c["reason"]),
        c["stage"] != "order",
        not c["amount"],
        c["ask_label"] not in ("price", "order"),
        -(c["last_out"] or 0),
    )


def _place(c):
    """Whoever has waited longest comes first; among nudges, the freshest is likeliest to revive."""
    if c["reason"] in NUDGES:
        return c["rank"], -(c["last_out"] or 0)
    return c["rank"], (c["remind_at"] if c["reason"] == "due" else c["last_in"]) or 0


class Today:
    def __init__(self, crm):
        self.crm, self.db = crm, crm.db

    def tries(self):
        """Per contact: on how many days did we write since they last wrote?"""
        rows = self.db.all("""SELECT c.id, count(DISTINCT date(m.ts+19800,'unixepoch')) AS n FROM contacts c
            JOIN messages m ON m.contact_id=c.id AND m.direction='out' AND m.ts>coalesce(c.last_in,0) GROUP BY c.id""")
        return {r["id"]: r["n"] for r in rows}

    def people(self, member=None):
        """Each person at most once, most urgent first. With `member`, only theirs and nobody's."""
        now = self.crm.clock()
        nudges, tries, dues = self.crm.khata.nudges(now), self.tries(), self.crm.khata.dues()
        mine = " AND (owner_id=? OR owner_id IS NULL)" if member else ""
        out = []
        for c in self.db.all("SELECT * FROM contacts WHERE ignored=0" + mine, *([member] if member else [])):
            r = reason_for(c, now, tries.get(c["id"], 0), nudges.get(c["id"]))
            if r:
                out.append(dict(c, due=dues.get(c["id"], {}).get("due", 0), rank=r.rank, reason=r.name, why=r.why))
        # People already nudged today use up part of the day's share
        nudged = self.db.one(
            "SELECT count(*) n FROM contacts WHERE last_out>? AND last_in<last_out-?", day_end(now) - DAY, QUIET_AFTER
        )["n"]
        soft = sorted((c for c in out if c["reason"] in NUDGES), key=_best_chance)
        keep = {c["id"] for c in soft[: max(0, NUDGES_A_DAY - nudged)]}
        out = sorted((c for c in out if c["reason"] not in NUDGES or c["id"] in keep), key=_place)
        return [dict(c, draft=self.draft(c, c["reason"])) for c in out]

    def draft(self, c, reason):
        """A ready first line in the customer's own mix of languages.

        Plain templates: nothing is invented, and [gaps] are left for facts only the owner knows.
        """
        ask = c["ask"] or ""
        hinglish = not ask or re.search(r"[\u0900-\u097f]", ask) or re.search(HINGLISH, ask.lower())
        english, mixed = DRAFTS.get(reason if reason != "reply" else c["ask_label"], DRAFTS["reply"])
        text = (mixed if hinglish else english).format(n=first_name(c))
        text = re.sub(r"\s+([,.])", r"\1", text)
        if reason == "owes":
            text = text.replace("{due}", rupees(self.crm.khata.due(c["id"])))
        if c["amount"]:
            text = text.replace("₹[amount]", rupees(c["amount"]))
        return text.replace("{upi}", self.crm.setting("upi") or "[UPI ID]").strip()
