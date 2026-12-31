"""The khata: what each customer took and what they paid, plus saved replies and offers sent one by one.

A contact's `amount` is the order being talked about now. Once goods are handed over or money comes in,
it is written into `entries` and the contact's amount is cleared.
"""

import re
from datetime import datetime
from statistics import median

from .extract import IST
from .words import DAY, first_name, rupees

ROUND_SIZE = 30  # people in one offer, each opened by hand
ROUND_REST = 7 * DAY  # nobody gets two offers in a week


class Khata:
    def __init__(self, crm):
        self.crm, self.db, self.clock = crm, crm.db, crm.clock

    # --- money --------------------------------------------------------------------------------
    def dues(self):
        """Per contact: the balance (minus means paid in advance) and since when it is unpaid."""
        lines = {}
        for e in self.db.all("SELECT contact_id,kind,amount,ts FROM entries ORDER BY ts,id"):
            lines.setdefault(e["contact_id"], []).append(e)
        return {id: dict(due=self.balance(es), since=self.unpaid_since(es)) for id, es in lines.items()}

    @staticmethod
    def balance(entries):
        return sum(e["amount"] if e["kind"] == "sale" else -e["amount"] for e in entries)

    @staticmethod
    def unpaid_since(entries):
        """Payments settle the oldest sale first. The date of the first sale they don't cover, or None."""
        paid = sum(e["amount"] for e in entries if e["kind"] == "payment")
        for e in entries:
            if e["kind"] == "sale":
                paid -= e["amount"]
                if paid < 0:
                    return e["ts"]
        return None

    def due(self, id):
        return self.balance(self.entries(id))

    def entries(self, id):
        return self.db.all("SELECT id,kind,amount,note,ts,member_id FROM entries WHERE contact_id=? ORDER BY ts,id", id)

    def twin(self, id, kind, amount):
        """The same money written down in the last day: a double tap, or two teammates confirming one payment."""
        return self.db.one(
            "SELECT e.ts, m.name AS by FROM entries e LEFT JOIN members m ON m.id=e.member_id WHERE e.contact_id=? AND e.kind=? AND e.amount=? AND e.ts>? ORDER BY e.id DESC",
            id,
            "payment" if kind == "received" else "sale",
            amount,
            self.clock() - DAY,
        )

    def _write(self, id, member, what, lines, **contact):
        """Add ledger lines and change the contact as one step that a single Undo takes back."""
        with self.db:
            now = self.clock()
            ids = [
                self.db.run(
                    "INSERT INTO entries(contact_id,kind,amount,note,ts,member_id) VALUES(?,?,?,?,?,?)",
                    id,
                    kind,
                    amount,
                    note,
                    now,
                    member,
                ).lastrowid
                for kind, amount, note in lines
            ]
            return self.crm.change(id, what, member, entries=ids, **contact)

    def received(self, id, amount, member, note=None, total=None, advance=None):
        """Money really came. It settles what they already owe first; only the rest can be for a new order.

        `total` is the whole bill when this is only part of it. `advance` says nothing was given for it yet.
        """
        with self.db:
            c = self.crm.contact(id)
            owed, order = self.due(id), c["amount"] or 0
            if advance is None:
                advance = bool(re.search(r"(?i)\badvance\b", note or ""))
            old_bill = owed > 0 and amount <= owed
            if old_bill or advance:
                sale = 0
            elif total or order:
                sale = max(total or order, amount if total else 0)
            else:
                sale = 0 if owed > 0 else amount  # nothing on record: for something sold just now
            left = owed + sale - amount
            lines = ([("sale", sale, note)] if sale else []) + [("payment", amount, None if sale else note)]
            what = f"{rupees(amount)} received" + (f", {rupees(left)} still to come" if left > 0 else "")
            fields = dict(says_paid=0, claimed=None, needs_reply=0)
            if sale or not order:
                fields["amount"] = None  # booked, or there was none
                in_talks = old_bill and c["stage"] in ("new", "talking", "lost")
                if not in_talks:
                    fields["stage"] = "order" if left > 0 or advance else "paid"
            return self._write(id, member, what, lines, **fields)

    def gave(self, id, amount, member, note=None):
        """Goods or work handed over, to be paid later (udhaar). An advance covers it as far as it goes."""
        with self.db:
            stage = "order" if self.due(id) + amount > 0 else "paid"
            what = f"{rupees(amount)} added to their khata"
            return self._write(id, member, what, [("sale", amount, note)], stage=stage, amount=None)

    def rhythm(self, sale_times):
        """Days between purchases for someone with at least three purchase days, else None."""
        days = sorted({int((t + 19800) // DAY) for t in sale_times})
        if len(days) < 3:
            return None
        gap = median(b - a for a, b in zip(days, days[1:], strict=False))
        return gap if gap >= 3 else None

    def nudges(self, now):
        """Quieter reasons to write: money owed for a week, and regulars whose usual day has passed."""
        out, sales = {}, {}
        for e in self.db.all("SELECT contact_id,ts FROM entries WHERE kind='sale' ORDER BY ts"):
            sales.setdefault(e["contact_id"], []).append(e["ts"])

        for id, d in self.dues().items():
            if d["due"] > 0 and now - d["since"] > 7 * DAY:
                out[id] = ("owes", f"Owes {rupees(d['due'])} since {self.day(d['since'])}")
            elif (
                d["due"] <= 0
                and (gap := self.rhythm(sales.get(id, [])))
                and gap <= (now - sales[id][-1]) / DAY < 2 * gap + 1
            ):
                out[id] = ("again", f"Buys about every {round(gap)} days. Last time was {self.day(sales[id][-1])}")
        return out

    @staticmethod
    def day(ts):
        d = datetime.fromtimestamp(ts, IST)
        return f"{d.day} {d:%b}"

    def book(self):
        """The money page."""
        now = self.clock()
        today = datetime.fromtimestamp(now, IST).replace(hour=0, minute=0, second=0, microsecond=0)
        month, week = today.replace(day=1).timestamp(), today.timestamp() - 6 * DAY
        people = {c["id"]: c for c in self.db.all("SELECT * FROM contacts")}
        dues = self.dues()

        def with_due(c):
            return dict(c, due=dues.get(c["id"], {}).get("due", 0))

        def came(since):
            return self.db.one("SELECT coalesce(sum(amount),0) n FROM entries WHERE kind='payment' AND ts>=?", since)[
                "n"
            ]

        owing = sorted(
            (dict(people[i], due=d["due"], since=d["since"]) for i, d in dues.items() if d["due"] > 0),
            key=lambda c: -c["due"],
        )
        return dict(
            owed=sum(c["due"] for c in owing),
            owing=owing,
            week=came(week),
            month=came(month),
            claims=[with_due(c) for c in people.values() if c["says_paid"]],
            orders=[
                with_due(c) for c in people.values() if c["stage"] == "order" and c["amount"] and not c["says_paid"]
            ],
            new_people=self.db.one("SELECT count(*) n FROM contacts WHERE created_at>=?", week)["n"],
            recent=self.db.all(
                "SELECT e.id,e.kind,e.amount,e.note,e.ts,e.contact_id,c.name FROM entries e JOIN contacts c ON c.id=e.contact_id ORDER BY e.ts DESC,e.id DESC LIMIT 12"
            ),
        )

    # --- saved replies ------------------------------------------------------------------------
    def replies(self):
        return self.db.all("SELECT id,title,body FROM replies ORDER BY title COLLATE NOCASE")

    def fill(self, text, c):
        """Put real values into {name}, {amount}, {upi} and {shop}. What we don't know becomes a [gap] to fill by hand."""

        money = max(0, self.due(c["id"])) or c["amount"]
        values = dict(
            name=first_name(c),
            amount=rupees(money) if money else "[amount]",
            upi=self.crm.setting("upi") or "[UPI ID]",
            shop=self.crm.setting("business") or "[shop name]",
        )
        text = re.sub(r"\{(name|amount|upi|shop)\}", lambda m: values[m[1]], text)
        return re.sub(r"[ \t]+([,.!])", r"\1", text).strip()

    # --- offers, one person at a time -----------------------------------------------------------
    GROUPS = dict(bought="Bought before", asked="Asked but never bought", regular="Bought 3 times or more")

    # Why someone must not get an offer now. Checked again at every step, since a round can stay open for days.
    BLOCKED = """(c.phone IS NULL OR c.ignored=1 OR c.stop=1 OR c.problem=1
        OR c.id IN (SELECT s.contact_id FROM round_people s WHERE s.state='sent' AND s.ts>?))"""

    def group(self, key):
        """People for an offer: have a number, never asked us to stop, and got no offer this week."""
        now = self.clock()
        people = self.db.all(
            """SELECT c.*, (SELECT count(*) FROM entries e WHERE e.contact_id=c.id AND e.kind='sale') AS sales FROM contacts c
            WHERE NOT """
            + self.BLOCKED,
            now - ROUND_REST,
        )
        want = dict(
            bought=lambda c: c["sales"] or c["stage"] == "paid",
            asked=lambda c: not c["sales"] and c["stage"] in ("new", "talking", "lost"),
            regular=lambda c: c["sales"] >= 3,
        )[key]
        return sorted((c for c in people if want(c)), key=lambda c: -max(c["last_in"] or 0, c["last_out"] or 0))[
            :ROUND_SIZE
        ]

    def start_round(self, text, ids, member):
        with self.db:
            allowed = {c["id"] for k in self.GROUPS for c in self.group(k)}
            ids = [i for i in dict.fromkeys(ids) if i in allowed][:ROUND_SIZE]
            if not ids:
                raise ValueError("Pick at least one person")
            r = self.db.run("INSERT INTO rounds(body,ts,member_id) VALUES(?,?,?)", text, self.clock(), member).lastrowid
            for i in ids:
                self.db.run("INSERT INTO round_people(round_id,contact_id) VALUES(?,?)", r, i)
            return r

    def round(self, id):
        self._skip_blocked(id)
        r = self.db.one("SELECT * FROM rounds WHERE id=?", id)
        if not r:
            return None
        people = self.db.all(
            "SELECT c.id,c.name,c.phone,c.amount,p.state FROM round_people p JOIN contacts c ON c.id=p.contact_id WHERE p.round_id=? ORDER BY p.rowid",
            id,
        )
        return dict(r, people=[dict(p, text=self.fill(r["body"], p)) for p in people])

    def _skip_blocked(self, round_id):
        now = self.clock()
        self.db.run(
            "UPDATE round_people SET state='skipped',ts=? WHERE round_id=? AND state='todo' AND contact_id IN (SELECT c.id FROM contacts c WHERE "
            + self.BLOCKED
            + ")",
            now,
            round_id,
            now - ROUND_REST,
        )

    def rounds(self):
        return self.db.all("""SELECT r.id,r.body,r.ts,count(p.contact_id) AS total,sum(p.state<>'todo') AS done FROM rounds r JOIN round_people p ON p.round_id=r.id
            GROUP BY r.id ORDER BY r.id DESC LIMIT 5""")

    def mark(self, round_id, contact_id, state):
        with self.db:
            self._skip_blocked(round_id)
            return (
                self.db.run(
                    "UPDATE round_people SET state=?,ts=? WHERE round_id=? AND contact_id=? AND state='todo'",
                    state,
                    self.clock(),
                    round_id,
                    contact_id,
                ).rowcount
                == 1
            )


STARTERS = [
    (
        "How to pay",
        "Hi {name}, {amount} is due. Please pay by UPI to {upi} and send me a message once done. Thank you, {shop}",
    ),
    ("Shop address", "We are at [address]. Open [timings]. - {shop}"),
    ("Thank you", "Thank you {name} ji! Kuch bhi chahiye ho toh message kar dijiye. - {shop}"),
]
