"""Past chats that arrive when a shop connects its number: what still matters today, and names from the phone book."""

from .words import DAY

READ = 30 * DAY  # older history is stored, but the model isn't asked about it: it couldn't change anything today
STALE = 7 * DAY


class History:
    def __init__(self, crm):
        self.crm, self.db = crm, crm.db

    def add(self, items):
        """One chunk. Chunks can come in any order and more than once."""
        new = self.crm.add(items, keep_text=self.crm.setting("keep_text") == "1")
        self.calm()
        return new

    def calm(self):
        """Six months of chats must not become six months of chores.

        A question from weeks ago, or a payment or complaint you have answered since, is not today's work.
        Anything a customer wrote after connecting is left alone.
        """
        now = self.crm.clock()
        with self.db:
            flagged = self.db.all(
                "SELECT * FROM contacts WHERE needs_reply=1 OR says_paid=1 OR problem=1 OR needs_date=1 OR remind_at<?",
                now,
            )
            for c in flagged:
                up = {}
                if c["needs_reply"] and self._old(c, None):
                    up["needs_reply"] = 0
                if c["says_paid"] and self._old(c, "payment"):
                    up.update(says_paid=0, claimed=None)
                if c["problem"] and self._old(c, "problem"):
                    up["problem"] = 0
                if c["needs_date"] and self._old(c, "later"):
                    up["needs_date"] = 0
                if (
                    c["remind_note"] == "auto"
                    and c["remind_at"]
                    and c["remind_at"] < now - STALE
                    and self._old(c, "later")
                ):
                    up.update(remind_at=None, remind_note=None)
                self.db.update("contacts", c["id"], **up)

    def _old(self, c, label):
        """Is the message behind this flag old history that needs nothing now?"""
        q = "SELECT ts,via FROM messages WHERE contact_id=? AND direction='in' AND (? IS NULL OR label=?) ORDER BY ts DESC LIMIT 1"
        m = self.db.one(q, c["id"], label, label)
        if not m or m["via"] != "history":
            return False
        age = self.crm.clock() - m["ts"]
        answered = (c["last_out"] or 0) > m["ts"]
        return age > STALE or (label in ("payment", "problem") and answered and age > 2 * DAY)

    # --- names -----------------------------------------------------------------------------------
    def learn_name(self, phone, user_id, name, keep):
        """A name from the owner's phone book. People who never wrote don't belong in a CRM, so an unknown name is
        held only while past chats are still arriving (`keep`)."""
        if not name:
            return
        with self.db:
            c = self.db.one("SELECT id FROM contacts WHERE phone=? OR user_id=?", phone, user_id)
            if c:
                self.db.update("contacts", c["id"], name=name[:120])
            elif keep:
                self.db.run("DELETE FROM names WHERE phone=? OR user_id=?", phone, user_id)
                self.db.run("INSERT INTO names VALUES(?,?,?)", phone, user_id, name[:120])

    def name_for(self, phone, user_id):
        n = self.db.one("SELECT name FROM names WHERE phone=? OR user_id=?", phone, user_id)
        return n["name"] if n else ""

    def forget_names(self):
        self.db.run("DELETE FROM names")
