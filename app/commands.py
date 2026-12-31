"""Commands a teammate can text to the business number."""

import re
from datetime import datetime

from . import extract
from .extract import IST
from .words import STAGES, nice, rupees

HELP = """Text me:
*due* - who to message today
*find riya*
*note riya: wants blue*
*remind riya friday 4pm*
*paid riya 1500*"""


class Commands:
    def __init__(self, crm):
        self.crm = crm
        self.verbs = dict(find=self.find, note=self.note, remind=self.remind, paid=self.paid)

    def answer(self, text, member):
        text = text.strip()
        if text.lower() in ("due", "today", "aaj", "list"):
            return self.due()
        m = re.match(r"(find|note|remind|paid)\s+(.+)", text, re.I | re.S)
        return self.verbs[m[1].lower()](m[2].strip(), member) if m else HELP

    def who(self, name):
        """(contact, None), or (None, what to answer) if nobody or several people match."""
        name = name.strip()
        hits = self.crm.search(name)
        exact = [c for c in hits if c["name"].lower() == name.lower()]
        if len(exact) == 1:
            return exact[0], None
        if not hits:
            return None, f"I can't find “{name}”."
        if len(hits) > 1:
            return None, "Which one?\n" + "\n".join(f"- {c['name']} {c['phone'] or ''}" for c in hits[:8])
        return hits[0], None

    def name_then_rest(self, text):
        """Split "riya shah friday 4pm": the name is the longest run of leading words that matches somebody."""
        words = text.split()
        for k in range(len(words), 0, -1):
            if self.crm.search(" ".join(words[:k])):
                return " ".join(words[:k]), " ".join(words[k:])
        return words[0], " ".join(words[1:])

    def due(self):
        people = self.crm.today()
        if not people:
            return "Nobody is waiting. All clear ✅"
        lines = [f"{i}. {c['name'] or c['phone'] or 'Unknown'}: {c['why']}" for i, c in enumerate(people[:15], 1)]
        if len(people) > 15:
            lines.append(f"…and {len(people) - 15} more")
        return "\n".join(lines)

    def find(self, text, member):
        c, problem = self.who(text)
        if problem:
            return problem
        owes = self.crm.khata.due(c["id"])
        lines = [
            f"*{c['name']}* {c['phone'] or ''}",
            STAGES[c["stage"]] + (f", {rupees(c['amount'])}" if c["amount"] else ""),
            owes > 0 and f"Owes {rupees(owes)}",
            c["ask"] and f"Last asked: {c['ask']}",
            c["remind_at"] and f"Follow up {nice(c['remind_at'])}",
        ]
        return "\n".join(x for x in lines if x)

    def note(self, text, member):
        name, sep, body = text.partition(":")
        if not sep:
            return "Write it like this: *note riya: wants blue*"
        c, problem = self.who(name)
        if problem:
            return problem
        self.crm.note(c["id"], body.strip(), member)
        return f"Noted on {c['name']} ✅"

    def paid(self, text, member):
        name, rest = self.name_then_rest(text)
        c, problem = self.who(name)
        if problem:
            return problem
        amount = extract.amount(rest, bare=True) or c["claimed"] or c["amount"]
        if not amount:
            self.crm.change(c["id"], "Marked paid", member, stage="paid", says_paid=0, claimed=None)
            return f"{c['name']} marked paid ✅"
        if self.crm.khata.twin(c["id"], "received", amount) and not re.search(r"(?i)\bagain\b", rest):
            return f"{rupees(amount)} from {c['name']} is already written in the last day. If this is another payment, text: paid {name} {amount} again"
        advance = bool(re.search(r"(?i)\badvance\b", rest)) or None
        self.crm.khata.received(c["id"], amount, member, advance=advance)
        left = self.crm.khata.due(c["id"])
        still = (
            f" {rupees(left)} still to come." if left > 0 else f" {rupees(-left)} kept as advance." if left < 0 else ""
        )
        return f"{rupees(amount)} from {c['name']} written down ✅{still}"

    def remind(self, text, member):
        name, rest = self.name_then_rest(text)
        c, problem = self.who(name)
        if problem:
            return problem
        now = self.crm.clock()
        date = extract.when(rest, datetime.fromtimestamp(now, IST))
        if not date or date.timestamp() <= now:
            return "When? For example: *remind riya friday 4pm*"
        at = date.timestamp()
        self.crm.change(c["id"], f"Reminder set for {nice(at)}", member, remind_at=at, remind_note=None)
        return f"I'll bring up {c['name']} on {nice(at)} ✅"
