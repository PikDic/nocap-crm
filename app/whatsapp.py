"""Everything WhatsApp: Cloud API webhooks, sending, and exported chat files."""

import hashlib
import hmac
import io
import re
import zipfile
from datetime import datetime

from .extract import IST


def phone(s, default_cc="91"):
    d = re.sub(r"\D", "", s or "")
    if d.startswith("00"):
        d = d[2:]
    if len(d) == 11 and d[0] == "0":
        d = d[1:]
    if len(d) == 10:
        d = default_cc + d
    return d if 8 <= len(d) <= 15 else None


def signed(secret, body, header):
    want = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(want.encode(), (header or "").encode())


MEDIA = dict(
    image="📷 Photo",
    video="🎬 Video",
    audio="🎤 Voice message",
    document="📄 Document",
    sticker="Sticker",
    location="📍 Location",
    contacts="👤 Contact card",
    media_placeholder="📎 Media",
    unsupported="Message type not supported",
)


def body_of(m):
    t = m.get("type", "text")
    x = m.get(t) if isinstance(m.get(t), dict) else {}
    if t == "text":
        return x.get("body", "")
    if t == "button":
        return x.get("text", "")
    if t == "interactive":
        return (x.get("button_reply") or x.get("list_reply") or {}).get("title", "")
    if t == "order":
        return f"🛒 Cart order, {len(x.get('product_items', []))} item(s)"
    if t in ("reaction", "system", "edit", "revoke"):
        return None
    return " ".join(p for p in (MEDIA.get(t, f"[{t}]"), x.get("caption") or x.get("filename")) if p)


def _person(contacts, ph, uid):
    """The entry in a webhook's contact list for this phone number or business-scoped id."""
    for c in contacts:
        if (ph and c.get("wa_id") == ph) or (uid and c.get("user_id") == uid):
            return c
    return contacts[0] if len(contacts) == 1 else {}


def _message(m, own, direction, ph, uid, name="", history=False):
    """One message as a flat dict in a list, or an empty list for things that aren't messages, such as reactions."""
    body = body_of(m)
    if not body or not m.get("id") or not (ph or uid):
        return []
    ts = float(m.get("timestamp") or 0)
    who = dict(phone=phone(ph), user_id=uid, name=name)
    return [dict(who, kind="message", own=own, id=m["id"], ts=ts, body=body, direction=direction, history=history)]


def parse(payload):
    """Flatten a webhook into dicts of kind message | contact | status, oldest first.

    `phone` can be missing: customers with a WhatsApp username may show up only as a business-scoped `user_id`.
    """
    out = []
    for e in payload.get("entry", []):
        for ch in e.get("changes", []):
            f, v = ch.get("field"), ch.get("value", {})
            own = v.get("metadata", {}).get("phone_number_id")
            who = v.get("contacts", [])

            if f == "messages":
                for m in v.get("messages", []):
                    # Photos the shop itself sent long ago are repeated here after a history sync
                    ours = m.get("from") and m["from"] == phone(v.get("metadata", {}).get("display_phone_number"))
                    if m.get("group_id") or ours:
                        continue
                    c = _person(who, m.get("from"), m.get("from_user_id"))
                    pr = c.get("profile", {})
                    out += _message(
                        m,
                        own,
                        "in",
                        m.get("from") or c.get("wa_id"),
                        m.get("from_user_id") or c.get("user_id"),
                        pr.get("name") or pr.get("username") or "",
                    )
                for s in v.get("statuses", []):
                    out.append(dict(kind="status", own=own, id=s.get("id"), status=s.get("status")))
            elif f == "smb_message_echoes":
                for m in v.get("message_echoes", []):
                    out += _message(
                        m,
                        own,
                        "out",
                        m.get("to"),
                        m.get("to_user_id"),
                        _person(who, m.get("to"), m.get("to_user_id")).get("profile", {}).get("username") or "",
                    )
            elif f == "history":
                for h in v.get("history", []):
                    for t in h.get("threads", []):
                        c = t.get("context", {})
                        ph, uid = t.get("id") or c.get("wa_id"), c.get("user_id")
                        for m in t.get("messages", []):
                            inn = bool(m.get("from_user_id")) or (ph and m.get("from") == ph)
                            out += _message(m, own, "in" if inn else "out", ph, uid, c.get("username") or "", True)
            elif f == "smb_app_state_sync":
                for s in v.get("state_sync", []):
                    c = s.get("contact", {})
                    if s.get("type") == "contact" and s.get("action") == "add":
                        out.append(
                            dict(
                                kind="contact",
                                own=own,
                                phone=phone(c.get("phone_number")),
                                user_id=c.get("user_id"),
                                name=c.get("full_name") or c.get("first_name") or "",
                            )
                        )
    return sorted(out, key=lambda x: x.get("ts", 0))


class Cloud:
    """Sends through the official Cloud API. Free-form text is only allowed within 24 hours of the customer's last message."""

    def __init__(self, token, phone_id, version="v26.0", base="https://graph.facebook.com", on_expired=None):
        self.token, self.phone_id, self.version, self.base = token, phone_id, version, base
        self.on_expired = on_expired or (lambda: None)

    def send(self, text, phone=None, user_id=None):
        import httpx

        body = dict(
            messaging_product="whatsapp",
            recipient_type="individual",
            type="text",
            text=dict(preview_url=False, body=text),
        )
        body.update({"to": phone} if phone else {"recipient": user_id})
        r = httpx.post(
            f"{self.base}/{self.version}/{self.phone_id}/messages",
            json=body,
            headers=dict(Authorization=f"Bearer {self.token}"),
            timeout=20,
        )
        if r.status_code >= 300:
            try:
                error = r.json()["error"]
                message, code = error["message"], error.get("code")
            except (ValueError, KeyError, TypeError):
                raise SendError(f"WhatsApp answered {r.status_code}") from None
            if code == 190:
                self.on_expired()
                raise SendError("the connection has run out. Connect WhatsApp again on the Shop page")
            raise SendError(message)
        return r.json()["messages"][0]["id"]


class SendError(Exception):
    pass


_LINE = re.compile(
    r"^\[?(\d{1,4})[/.\-](\d{1,2})[/.\-](\d{2,4}),?\s+(\d{1,2})[:.](\d{2})(?:[:.](\d{2}))?\s*([ap])?\.?\s*(?:m\.?)?\]?\s*(?:-\s+)?(.*)$",
    re.I | re.S,
)
_MEDIA = re.compile(
    r"^(<media omitted>|<मीडिया.*>|(image|video|audio|sticker|gif|document) omitted|.*\(file attached\)|<attached: .*>)$",
    re.I,
)


class ExportError(Exception):
    pass


def read_export(data, filename=""):
    """An exported chat (.txt, or the .zip WhatsApp makes) to {title, senders, messages:[(ts, sender, body)]}."""
    if data[:2] == b"PK":
        try:
            z = zipfile.ZipFile(io.BytesIO(data))
            inner = [i for i in z.infolist() if i.filename.lower().endswith(".txt")]
            if not inner:
                raise ExportError("There is no chat text in this zip.")
            i = next((x for x in inner if x.filename.rsplit("/", 1)[-1].lower() == "_chat.txt"), inner[0])
            if i.file_size > 20_000_000:
                raise ExportError("This chat is too large.")
            filename = filename if i.filename.endswith("_chat.txt") else i.filename
            with z.open(i) as f:
                data = f.read(20_000_001)
            if len(data) > 20_000_000:
                raise ExportError("This chat is too large.")
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError):
            raise ExportError("This zip could not be opened.") from None
    text = data.decode("utf-8-sig", "replace")
    raw = []
    for line in text.splitlines():
        line = re.sub(r"[\u200e\u200f\u202a-\u202e]", "", line).replace("\u202f", " ").replace("\u00a0", " ")
        m = _LINE.match(line)
        if m:
            raw.append([m.groups()[:7], m[8]])
        elif raw:
            raw[-1][1] += "\n" + line
    if not raw:
        raise ExportError("This doesn't look like a WhatsApp chat export.")
    # India writes day first. Switch to month first only if a date is impossible the other way.
    month_first = not any(int(g[0]) > 12 for g, _ in raw if len(g[0]) < 3) and any(int(g[1]) > 12 for g, _ in raw)
    msgs, senders = [], []
    for (a, b, c, h, mi, s, ap), rest in raw:
        who, sep, body = rest.partition(": ")
        if not sep:
            if rest.endswith(":"):
                who, body = rest[:-1], ""
            else:
                continue  # system line, such as the encryption notice
        body = body.strip().removesuffix("<This message was edited>").strip()
        if not body or re.match(
            r"(?i)^(this message was deleted|you deleted this message|missed (voice|video) call|messages and calls are end-to-end encrypted)",
            body,
        ):
            continue
        if len(who) > 80:
            continue
        y, mo, d = (
            (int(a), int(b), int(c))
            if len(a) == 4
            else (int(c), int(a), int(b))
            if month_first
            else (int(c), int(b), int(a))
        )
        h = int(h) % 12 + 12 * (ap.lower() == "p") if ap else int(h)
        try:
            ts = datetime(y + 2000 * (y < 100), mo, d, h, int(mi), int(s or 0), tzinfo=IST).timestamp()
        except ValueError:
            continue
        who = who.strip()
        if who not in senders:
            senders.append(who)
        msgs.append((ts, who, "📎 Media" if _MEDIA.match(body) else body))
    if not msgs:
        raise ExportError("No messages were found in this chat.")
    t = filename.rsplit("/", 1)[-1]
    t = re.sub(r"(?i)\.(txt|zip)$", "", t)
    t = re.sub(r"(?i)^whatsapp chat (with|-)\s*", "", t).strip()
    t = re.sub(r"\s*\(\d+\)$", "", t)
    return dict(title="" if t.lower() in ("_chat", "chat") else t, senders=senders, messages=msgs)
