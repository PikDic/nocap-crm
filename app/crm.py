"""The CRM itself: storage for people and messages. Every automatic move is logged and can be undone.

What a message means is in rules.py, the home screen in today.py, imports in importer.py,
chat commands in commands.py and money in khata.py.
"""

import json
import re
import secrets
import time

from .commands import Commands
from .history import READ, History
from .importer import Importer, SameName  # noqa: F401
from .khata import Khata
from .rules import after_incoming, after_outgoing, consequences, settle
from .today import Today
from .words import DAY, LABELS, STAGES  # noqa: F401

KEEP_TEXT = 7 * DAY  # message text is wiped after a week unless the owner chooses to keep chats


class CRM:
    def __init__(self, db, brain, cloud=None, clock=time.time):
        self.db, self.brain, self.cloud, self.clock = db, brain, cloud, clock
        db.run("INSERT OR IGNORE INTO settings VALUES('salt',?)", secrets.token_hex(16))
        self.salt = self.setting("salt")
        self.khata, self.importer = Khata(self), Importer(self)
        self._today, self._commands = Today(self), Commands(self)
        self.history = History(self)
        self.linked = False  # True when replies typed on the shop's phone reach us by themselves
        self.opened = []  # texts handed to a teammate's WhatsApp, to know who sent them once they come back

    def setting(self, k, v=None):
        if v is not None:
            self.db.run("INSERT INTO settings VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", k, v)
        r = self.db.one("SELECT v FROM settings WHERE k=?", k)
        return r["v"] if r else None

    # --- people -------------------------------------------------------------------------------
    def contact(self, id):
        return self.db.one("SELECT * FROM contacts WHERE id=?", id)

    def person(self, phone=None, user_id=None, name="", ts=None):
        """Find by phone or business-scoped id, joining the two records when WhatsApp shows both."""
        db = self.db
        with db:
            a = db.one("SELECT * FROM contacts WHERE phone=?", phone) if phone else None
            b = db.one("SELECT * FROM contacts WHERE user_id=?", user_id) if user_id else None
            if a and b and a["id"] != b["id"]:
                self.merge(a["id"], b["id"])
                a = self.contact(a["id"])
            c = a or b
            if not c:
                id = self.new_contact(phone, user_id, self.history.name_for(phone, user_id) or name, ts)
                return self.contact(id)
            up = {}
            if phone and not c["phone"]:
                up["phone"] = phone
            if user_id and c["user_id"] != user_id:
                up["user_id"] = user_id
            if name and not c["name"]:
                up["name"] = name[:120]
            db.update("contacts", c["id"], **up)
            return self.contact(c["id"])

    def new_contact(self, phone, user_id, name, ts=None):
        return self.db.run(
            "INSERT INTO contacts(phone,user_id,name,created_at) VALUES(?,?,?,?)",
            phone,
            user_id,
            name[:120],
            ts or self.clock(),
        ).lastrowid

    def merge(self, keep, gone):
        db = self.db
        with db:
            k, g = self.contact(keep), self.contact(gone)
            db.run("UPDATE messages SET contact_id=? WHERE contact_id=?", keep, gone)
            db.run("UPDATE entries SET contact_id=? WHERE contact_id=?", keep, gone)
            db.run("UPDATE OR IGNORE round_people SET contact_id=? WHERE contact_id=?", keep, gone)
            db.run("DELETE FROM contacts WHERE id=?", gone)
            newer = g if (g["last_in"] or 0) > (k["last_in"] or 0) else k
            order = list(STAGES)
            stage = (
                newer["stage"] if "lost" in (k["stage"], g["stage"]) else max(k["stage"], g["stage"], key=order.index)
            )
            up = {
                f: k[f] if k[f] is not None else g[f]
                for f in ("phone", "user_id", "amount", "owner_id", "remind_at", "remind_note")
            }
            db.update(
                "contacts",
                keep,
                **up,
                name=k["name"] or g["name"],
                stage=stage,
                says_paid=k["says_paid"] | g["says_paid"],
                claimed=k["claimed"] or g["claimed"],
                problem=k["problem"] | g["problem"],
                stop=k["stop"] | g["stop"],
                needs_reply=newer["needs_reply"],
                ask=newer["ask"],
                ask_label=newer["ask_label"],
                created_at=min(k["created_at"], g["created_at"]),
                last_in=max(k["last_in"] or 0, g["last_in"] or 0) or None,
                last_out=max(k["last_out"] or 0, g["last_out"] or 0) or None,
            )

    def change(self, id, what, member=None, message=None, entries=(), **f):
        """Update a contact and log what changed, so that it can be undone."""
        with self.db:
            c = self.contact(id)
            f = {k: v for k, v in f.items() if c[k] != v}
            if not f and not entries:
                return None
            self.db.update("contacts", id, **f)
            return self.db.run(
                "INSERT INTO events(contact_id,ts,member_id,message_id,what,before,after,entries) VALUES(?,?,?,?,?,?,?,?)",
                id,
                self.clock(),
                member,
                message,
                what,
                json.dumps({k: c[k] for k in f}),
                json.dumps(f),
                json.dumps(list(entries)) if entries else None,
            ).lastrowid

    def undo(self, event):
        with self.db:
            e = self.db.one("SELECT * FROM events WHERE id=? AND undone=0", event)
            if not e:
                return False
            c, before, after = self.contact(e["contact_id"]), json.loads(e["before"]), json.loads(e["after"])
            # Only put back what nobody has changed since
            self.db.update("contacts", c["id"], **{k: v for k, v in before.items() if c[k] == after[k]})
            for x in json.loads(e["entries"] or "[]"):
                self.db.run("DELETE FROM entries WHERE id=?", x)
            self.db.run("UPDATE events SET undone=1 WHERE id=?", event)
            return True

    # --- messages -----------------------------------------------------------------------------
    def react(self, id, text, label, ts, message=None):
        """Apply what one understood customer message changes."""
        fields, why = consequences(dict(self.contact(id), due=self.khata.due(id)), text, label, ts)
        if fields:
            return self.change(id, why, message=message, **fields)

    def sent_by_hand(self, id, text, member):
        """A message a teammate sent from their own phone."""
        self.add(
            [
                dict(
                    id="man:" + secrets.token_hex(12),
                    contact_id=id,
                    ts=self.clock(),
                    body=text,
                    direction="out",
                    member_id=member,
                    via="manual",
                )
            ]
        )

    def add(self, items, keep_text=True):
        """Store messages (dicts with id, phone/user_id/contact_id, name, ts, body, direction). Safe to repeat."""
        fresh, now, known = [], self.clock(), {}
        items = [m for m in items if not self.is_ignored(m)]

        def matters(m):
            return m["direction"] == "in" and not (m.get("via") == "history" and now - m["ts"] > READ)

        reads = iter(self.brain.read([m["body"] for m in items if matters(m)]))
        for m in items:
            label, conf = settle(m["body"], *next(reads), self.brain.threshold) if matters(m) else (None, None)
            with self.db:
                if m.get("contact_id"):
                    c = self.contact(m["contact_id"])
                else:
                    c = self.person(m.get("phone"), m.get("user_id"), m.get("name", ""), m["ts"])
                if self.db.one("SELECT 1 FROM messages WHERE wa_id=?", m["id"]):
                    continue
                fp = self.importer.fingerprint(m["direction"], m["body"])
                if m.get("via") in ("import", "history"):  # these replay the past, so part of it may already be here
                    if c["id"] not in known:
                        known[c["id"]] = self.importer.known(c["id"])
                    if self.importer.match(known[c["id"]], fp, m["ts"]):
                        continue
                if m["direction"] == "out" and m.get("via") == "webhook" and not m.get("member_id"):
                    if self.logged_by_hand(c["id"], fp, m):
                        continue
                    m["member_id"] = self.who_opened(c["id"], fp)
                late = m["ts"] < (c["last_in"] or 0)
                mid = self.db.run(
                    "INSERT INTO messages(wa_id,contact_id,direction,body,ts,label,conf,member_id,status,via,fp) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    m["id"],
                    c["id"],
                    m["direction"],
                    m["body"] if keep_text else "",
                    m["ts"],
                    label,
                    conf,
                    m.get("member_id"),
                    m.get("status"),
                    m.get("via"),
                    fp,
                ).lastrowid
                sure = label is not None and conf >= self.brain.threshold
                changes = after_incoming(c, m, label, sure) if m["direction"] == "in" else after_outgoing(c, m)
                self.db.update("contacts", c["id"], **changes)
                # Old or out-of-order history must not move anyone today
                if sure and not late and now - m["ts"] < 30 * DAY:
                    self.react(c["id"], m["body"], label, m["ts"], mid)
                fresh.append(mid)
        return fresh

    def is_ignored(self, m):
        c = self.db.one(
            "SELECT ignored FROM contacts WHERE id=? OR phone=? OR user_id=? ORDER BY ignored DESC",
            m.get("contact_id"),
            m.get("phone"),
            m.get("user_id"),
        )
        return bool(c and c["ignored"])

    def ignore(self, id, member):
        """Family, suppliers, friends: off every list, and nothing they write is stored any more.
        What they wrote before is hidden now and deleted by tidy() a day later, so a wrong tap can be undone."""
        with self.db:
            return self.change(
                id,
                "Not a customer",
                member,
                ignored=1,
                needs_reply=0,
                says_paid=0,
                problem=0,
                needs_date=0,
                remind_at=None,
                claimed=None,
            )

    def remember_opened(self, id, text, member):
        now = self.clock()
        self.opened = [o for o in self.opened if now - o[3] < DAY][-200:]
        self.opened.append((id, self.importer.fingerprint("out", text), member, now))

    def who_opened(self, id, fp):
        return next((o[2] for o in reversed(self.opened) if o[0] == id and o[1] == fp), None)

    def logged_by_hand(self, id, fp, m):
        """A reply somebody already ticked as sent, now confirmed by WhatsApp itself."""
        x = self.db.one(
            "SELECT id FROM messages WHERE contact_id=? AND fp=? AND via='manual' AND abs(ts-?)<3600", id, fp, m["ts"]
        )
        if x:
            self.db.update("messages", x["id"], wa_id=m["id"], via="webhook")
        return bool(x)

    def relabel(self, mid, label, member):
        with self.db:
            m = self.db.one("SELECT * FROM messages WHERE id=? AND direction='in'", mid)
            if not m:
                return False
            if m["label"] == label:  # "yes, that's right": nothing to redo
                self.db.update("messages", mid, conf=1.0, corrected=1)
                return True
            for e in self.db.all("SELECT id FROM events WHERE message_id=? AND undone=0 ORDER BY id DESC", mid):
                self.undo(e["id"])
            self.db.update("messages", mid, label=label, conf=1.0, corrected=1)
            c = self.contact(m["contact_id"])
            if c["last_in"] == m["ts"]:
                self.db.update("contacts", c["id"], ask_label=label)
            self.react(m["contact_id"], m["body"], label, m["ts"], mid)
            return True

    def tidy(self):
        now = self.clock()
        if self.setting("keep_text") != "1":
            self.db.run(
                "UPDATE messages SET body='' WHERE body<>'' AND direction<>'note' AND corrected=0 AND ts<?",
                now - KEEP_TEXT,
            )
        for c in self.db.all(
            """SELECT id FROM contacts c WHERE ignored=1 AND NOT EXISTS
               (SELECT 1 FROM events WHERE contact_id=c.id AND what='Not a customer' AND undone=0 AND ts>?)""",
            now - DAY,
        ):
            self.db.run("UPDATE messages SET body='' WHERE contact_id=? AND direction<>'note' AND body<>''", c["id"])
            self.db.update("contacts", c["id"], ask=None, ask_label=None)
        self.db.run("DELETE FROM sessions WHERE expires<?", now)
        self.db.run("DELETE FROM events WHERE ts<?", now - 30 * DAY)

    # --- what the screens and the team ask for ----------------------------------------------------
    def today(self, member=None):
        return self._today.people(member)

    def draft(self, c, reason):
        return self._today.draft(c, reason)

    def command(self, text, member):
        return self._commands.answer(text, member)

    def import_chat(self, chat, me, phone=None, name=None, same=None):
        return self.importer.read(chat, me, phone, name, same)

    def search(self, q):
        esc = re.sub(r"([\\%_])", r"\\\1", q)
        digits = re.sub(r"\D", "", q)
        found = self.db.all(
            "SELECT * FROM contacts WHERE name LIKE ? ESCAPE '\\' OR (? <> '' AND phone LIKE ?) ORDER BY max(coalesce(last_in,0),coalesce(last_out,0)) DESC LIMIT 200",
            f"%{esc}%",
            digits if len(digits) >= 4 else "",
            f"%{digits}%",
        )
        return [dict(c, ask=None) if c["ignored"] else c for c in found]

    def note(self, id, text, member):
        self.db.run(
            "INSERT INTO messages(contact_id,direction,body,ts,member_id) VALUES(?,'note',?,?,?)",
            id,
            text[:2000],
            self.clock(),
            member,
        )
