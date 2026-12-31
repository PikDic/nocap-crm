"""Exported chats: whose chat is it, and which of its messages are new?"""

import hashlib
import hmac
import re
import secrets

from .whatsapp import phone as normal_phone
from .words import DAY


class SameName(Exception):
    """Somebody with this name is already here and nothing proves it is the same person."""


class Importer:
    def __init__(self, crm):
        self.crm, self.db = crm, crm.db

    def read(self, chat, me, phone=None, name=None, same=None):
        """One exported one-to-one chat. Re-importing a longer export of the same chat only adds what is new.

        Two customers can share a name, so a name alone never joins two chats: either messages overlap or a person says so
        (`same` is a contact id, or "new")."""
        others = [s for s in chat["senders"] if s != me]
        if len(others) > 1:
            raise ValueError("This is a group chat. NoCapCRM reads one-to-one chats.")
        if not others:
            raise ValueError("The customer hasn't written anything in this chat.")
        who = name or chat["title"] or others[0]
        phone = phone or normal_phone(others[0] if re.fullmatch(r"[+\d\s()-]{8,}", others[0]) else "")
        with self.db:
            c = self.db.one("SELECT * FROM contacts WHERE phone=?", phone) if phone else None
            if not c and same not in (None, "new"):
                c = self.crm.contact(int(same))
            if not c and same != "new":
                alike = [
                    x
                    for x in self.db.all("SELECT * FROM contacts WHERE name=? COLLATE NOCASE", who)
                    if not (phone and x["phone"])
                ]
                c = next((x for x in alike if self.overlaps(x["id"], chat, me)), None)
                if not c and alike:
                    raise SameName(alike)
            if not c:
                started = chat["messages"][0][0]
                c = self.crm.contact(self.crm.new_contact(phone, None, who, started))
            elif phone and not c["phone"]:
                self.db.update("contacts", c["id"], phone=phone)
            items = [
                dict(
                    id="imp:" + secrets.token_hex(12),
                    contact_id=c["id"],
                    ts=ts,
                    body=body,
                    direction="out" if sender == me else "in",
                    via="import",
                )
                for ts, sender, body in chat["messages"]
            ]
            new = self.crm.add(items, keep_text=self.crm.setting("keep_text") == "1")
            c = self.crm.contact(c["id"])
            if c["needs_reply"] and self.crm.clock() - (c["last_in"] or 0) > 14 * DAY:
                self.db.update("contacts", c["id"], needs_reply=0)
        return c["id"], len(new)

    def fingerprint(self, direction, body):
        """Recognises a message after its text is wiped, without being readable itself."""
        return hmac.new(self.crm.salt.encode(), f"{direction}|{body}".encode(), hashlib.sha256).hexdigest()[:32]

    def known(self, id):
        out = {}
        for x in self.db.all("SELECT fp,ts,via FROM messages WHERE contact_id=? AND fp IS NOT NULL", id):
            out.setdefault(x["fp"], []).append((x["ts"], x["via"]))
        return out

    @staticmethod
    def match(known, fp, ts):
        """Take one stored copy of this message, if there is one. Exports only have minutes, and pasted or
        hand-logged messages carry the time they were entered, not the time they were sent."""
        for x in known.get(fp, []):
            if int(x[0] // 60) == int(ts // 60) or (x[1] in ("manual", "paste") and -120 <= x[0] - ts < 2 * DAY):
                known[fp].remove(x)
                return True
        return False

    def overlaps(self, id, chat, me):
        k = self.known(id)
        return any(self.match(k, self.fingerprint("out" if s == me else "in", b), ts) for ts, s, b in chat["messages"])
