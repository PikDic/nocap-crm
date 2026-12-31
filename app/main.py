import csv
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import time
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Literal, Optional
from urllib.parse import quote

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse
from pydantic import BaseModel, Field

from . import brain, extract, sample
from . import whatsapp as wa
from .crm import CRM, DAY, LABELS, STAGES, SameName
from .db import DB
from .khata import STARTERS
from .shop import add_routes

WEB = Path(__file__).parent.parent / "web"
FREE_SERVICE_MESSAGES = 1000  # per number per month since 1 October 2026
MAX_UPLOAD = 15_000_000


def pin_hash(pin, salt=None):
    salt = salt or secrets.token_hex(12)
    return salt + ":" + hashlib.scrypt(pin.encode(), salt=salt.encode(), n=2**14, r=8, p=1).hex()


def pin_ok(pin, stored):
    return hmac.compare_digest(pin_hash(pin, stored.split(":")[0]), stored)


class Setup(BaseModel):
    code: str
    name: str = Field(min_length=1, max_length=60)
    phone: str
    pin: str = Field(pattern=r"^\d{6}$")


class Login(BaseModel):
    phone: str
    pin: str = Field(max_length=12)


class Member(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    phone: str
    pin: str = Field(pattern=r"^\d{6}$")


class NewContact(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    phone: Optional[str] = None


class Patch(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=120)
    phone: Optional[str] = None
    stage: Optional[Literal["new", "talking", "order", "paid", "lost"]] = None
    amount: Optional[int] = Field(None, ge=0, le=10**9)
    owner_id: Optional[int] = None
    stop: Optional[bool] = None
    ignored: Optional[bool] = None  # not a customer
    says_paid: Optional[bool] = None
    problem: Optional[bool] = None
    needs_reply: Optional[bool] = None
    was: Optional[dict] = None  # what the screen showed, so that two people editing at once don't overwrite each other
    remind_at: Optional[float] = None
    remind_text: Optional[str] = Field(None, max_length=200)


class Text(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    seen: Optional[int] = None  # newest message on the sender's screen


class Paste(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    contact_id: Optional[int] = None
    name: str = Field("", max_length=120)
    phone: Optional[str] = None


class Relabel(BaseModel):
    label: Literal["enquiry", "price", "order", "payment", "status", "problem", "later", "not_interested", "chat"]


class Settings(BaseModel):
    upi: Optional[str] = Field(None, max_length=80, pattern=r"^\s*([\w.\-]{2,}@[A-Za-z][\w.\-]+)?\s*$")
    keep_text: Optional[bool] = None
    business: Optional[str] = Field(None, max_length=80)


CSP = "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"


def add_headers(app, csp=lambda path: CSP):
    @app.middleware("http")
    async def headers(req, call):
        if req.method in ("POST", "PATCH", "DELETE") and req.url.path.startswith("/api/"):
            # Cookies are SameSite=Strict; this header, which other sites cannot add, is the second lock
            if req.headers.get("x-nocap") != "1":
                return JSONResponse({"detail": "Bad request"}, 400)
        r = await call(req)
        r.headers.update(
            {
                "X-Content-Type-Options": "nosniff",
                "X-Frame-Options": "DENY",
                "Referrer-Policy": "no-referrer",
                "Content-Security-Policy": csp(req.url.path),
            }
        )
        if req.url.path.startswith("/api/"):
            r.headers["Cache-Control"] = "no-store"
        return r


def web_file(path):
    f = (WEB / (path or "index.html")).resolve()
    if not f.is_relative_to(WEB.resolve()) or not f.is_file():
        raise HTTPException(404)
    return FileResponse(
        f,
        headers={"Cache-Control": "no-cache"},
        media_type="application/manifest+json" if f.suffix == ".webmanifest" else None,
    )


def is_https(req):
    return req.url.scheme == "https" or req.headers.get("x-forwarded-proto") == "https"


def create(env=os.environ, clock=time.time, cloud=None, reader=None, line=None):
    """One shop. `line` tells how its WhatsApp number is doing when a service runs many shops (see service.py)."""
    db = DB(env.get("DB_PATH", "nocap.db"))
    if cloud is None and env.get("WA_TOKEN") and env.get("WA_PHONE_ID"):
        cloud = wa.Cloud(env["WA_TOKEN"], env["WA_PHONE_ID"], env.get("WA_API_VERSION", "v26.0"))
    crm = CRM(db, reader or brain.load(env.get("MODEL_DIR", str(WEB.parent / "model"))), cloud, clock)
    setup_code = env.get("SETUP_CODE") or secrets.token_hex(4)

    @asynccontextmanager
    async def life(app):
        crm.tidy()
        if not db.one("SELECT 1 FROM members"):
            print(f"\n  NoCapCRM setup code: {setup_code}\n", flush=True)
        yield

    app = FastAPI(lifespan=life, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.crm = crm
    last_tidy = [clock()]

    add_headers(app)

    def find_session(req):
        t = req.cookies.get("nocap")
        return t and db.one(
            "SELECT m.id,m.name,m.phone FROM sessions s JOIN members m ON m.id=s.member_id WHERE s.token=? AND s.expires>?",
            hashlib.sha256(t.encode()).hexdigest(),
            clock(),
        )

    def me(req: Request):
        m = find_session(req)
        if not m:
            raise HTTPException(401, "Please sign in")
        return m

    def need(id):
        c = crm.contact(id)
        if not c:
            raise HTTPException(404, "That person is not here any more")
        return c

    def phone_or_400(p):
        n = wa.phone(p)
        if not n:
            raise HTTPException(400, "That phone number doesn't look right")
        return n

    def start(resp, req, id):
        t = secrets.token_urlsafe(32)
        db.run("INSERT INTO sessions VALUES(?,?,?)", hashlib.sha256(t.encode()).hexdigest(), id, clock() + 60 * DAY)
        resp.set_cookie("nocap", t, max_age=60 * DAY, httponly=True, samesite="strict", secure=is_https(req))

    # --- sign in ---
    @app.get("/api/me")
    def whoami(req: Request):
        m = find_session(req)
        if not m:
            return dict(signed_in=False, fresh=not line and not db.one("SELECT 1 FROM members"), signup=bool(line))
        month = (
            datetime.fromtimestamp(clock(), extract.IST)
            .replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            .timestamp()
        )
        sent = db.one("SELECT count(*) n FROM messages WHERE via='api' AND ts>=?", month)["n"]
        return dict(
            signed_in=True,
            me=m,
            members=db.all("SELECT id,name,phone FROM members ORDER BY id"),
            stages=STAGES,
            labels=LABELS,
            business=crm.setting("business") or "",
            upi=crm.setting("upi") or "",
            keep_text=crm.setting("keep_text") == "1",
            people=db.one("SELECT count(*) n FROM contacts WHERE ignored=0")["n"],
            sample=bool(db.one("SELECT 1 FROM contacts WHERE phone LIKE ?", sample.NUMBERS + "%")),
            api=bool(crm.cloud),
            brain="rules" if crm.brain.name == "rules" else "model",
            line=line.status() if line else None,
            linked=crm.linked,
            approved=bool(line and line.approved),  # by Meta, to connect any shop
            sent=sent,
            free=FREE_SERVICE_MESSAGES,
        )

    @app.post("/api/setup")
    def setup(b: Setup, req: Request, resp: Response):
        with db:
            if db.one("SELECT 1 FROM members"):
                raise HTTPException(409, "Already set up. Please sign in.")
            if not hmac.compare_digest(b.code.strip().encode(), setup_code.encode()):
                raise HTTPException(403, "That setup code is wrong. It is printed where the app was started.")
            id = db.run(
                "INSERT INTO members(name,phone,pin) VALUES(?,?,?)",
                b.name.strip(),
                phone_or_400(b.phone),
                pin_hash(b.pin),
            ).lastrowid
            for t, body in STARTERS:
                db.run("INSERT INTO replies(title,body) VALUES(?,?)", t, body)
            start(resp, req, id)
        return dict(ok=True)

    def knows_pin(ph, pin):
        m = db.one("SELECT pin,locked_until FROM members WHERE phone=?", wa.phone(ph) or "")
        return bool(m and m["locked_until"] <= clock() and pin_ok(pin, m["pin"]))

    def check_pin(ph, pin):
        """The member, or an error. Five wrong PINs lock them out for 15 minutes."""
        m = db.one("SELECT * FROM members WHERE phone=?", wa.phone(ph) or "")
        if m and m["locked_until"] > clock():
            raise HTTPException(429, "Too many wrong PINs. Try again in 15 minutes.")
        ok = pin_ok(pin, m["pin"] if m else pin_hash("000000", "x" * 24))
        if not m or not ok:
            if m:
                n = m["fails"] + 1
                db.update("members", m["id"], fails=0 if n >= 5 else n, locked_until=clock() + 900 if n >= 5 else 0)
            raise HTTPException(401, "Phone number or PIN is wrong")
        db.update("members", m["id"], fails=0, locked_until=0)
        return m

    @app.post("/api/login")
    def login(b: Login, req: Request, resp: Response):
        m = check_pin(b.phone, b.pin)
        start(resp, req, m["id"])
        return dict(ok=True)

    @app.post("/api/logout")
    def logout(req: Request, resp: Response, m=Depends(me)):
        db.run("DELETE FROM sessions WHERE token=?", hashlib.sha256(req.cookies["nocap"].encode()).hexdigest())
        resp.delete_cookie("nocap")
        return dict(ok=True)

    @app.post("/api/members")
    def add_member(b: Member, m=Depends(me)):
        p = phone_or_400(b.phone)
        if db.one("SELECT 1 FROM members WHERE phone=?", p):
            raise HTTPException(409, "That number is already on the team")
        db.run("INSERT INTO members(name,phone,pin) VALUES(?,?,?)", b.name.strip(), p, pin_hash(b.pin))
        return dict(ok=True)

    @app.delete("/api/members/{id}")
    def drop_member(id: int, m=Depends(me)):
        if id == m["id"]:
            raise HTTPException(400, "You can't remove yourself")
        db.run("DELETE FROM members WHERE id=?", id)
        return dict(ok=True)

    @app.post("/api/settings")
    def settings(b: Settings, m=Depends(me)):
        if b.keep_text is not None:
            crm.setting("keep_text", "1" if b.keep_text else "0")
            crm.tidy()
        if b.upi is not None:
            crm.setting("upi", b.upi.strip())
        if b.business is not None:
            crm.setting("business", b.business.strip())
        return dict(ok=True)

    add_routes(app, crm.khata, me, need)

    @app.post("/api/sample")
    def add_sample(m=Depends(me)):
        with db:
            if db.one("SELECT 1 FROM contacts"):
                raise HTTPException(409, "You already have people here")
            sample.add(crm, m["id"])
        return dict(ok=True)

    @app.delete("/api/sample")
    def drop_sample(m=Depends(me)):
        sample.remove(crm)
        return dict(ok=True)

    # --- people ---
    @app.get("/api/today")
    def today(mine: bool = False, m=Depends(me)):
        if clock() - last_tidy[0] > 6 * 3600:
            last_tidy[0] = clock()
            crm.tidy()
        return crm.today(m["id"] if mine else None)

    @app.get("/api/contacts")
    def contacts(q: str = "", m=Depends(me)):
        dues = crm.khata.dues()
        return [dict(c, due=(dues.get(c["id"]) or {}).get("due") or 0) for c in crm.search(q[:100].strip())]

    @app.post("/api/contacts")
    def add_contact(b: NewContact, m=Depends(me)):
        p = phone_or_400(b.phone) if b.phone else None
        old = p and db.one("SELECT id FROM contacts WHERE phone=?", p)
        if old:
            return dict(id=old["id"], existed=True)
        return dict(id=crm.person(p, None, b.name.strip())["id"], existed=False)

    @app.get("/api/contacts/{id}")
    def contact(id: int, m=Depends(me)):
        c = need(id)
        ms = db.all(
            "SELECT * FROM (SELECT id,direction,body,ts,label,conf,corrected,member_id,status FROM messages WHERE contact_id=? AND body<>'' ORDER BY ts DESC,id DESC LIMIT 200) ORDER BY ts,id",
            id,
        )
        for x in ms:
            if not x["corrected"] and (x["conf"] or 0) < crm.brain.threshold:
                x["label"] = None
        n = db.one("SELECT count(*) n FROM messages WHERE contact_id=? AND body=''", id)["n"]
        if c["ignored"]:  # about to be deleted, so not shown any more; the team's own notes stay
            c, ms = dict(c, ask=None), [x for x in ms if x["direction"] == "note"]
        today = next((x for x in crm.today() if x["id"] == id), None)
        window = bool(
            c["last_in"]
            and clock() - c["last_in"] < DAY
            and db.one(
                "SELECT 1 FROM messages WHERE contact_id=? AND direction='in' AND via IN ('webhook','history') AND ts>?",
                id,
                clock() - DAY,
            )
        )
        return dict(
            c,
            messages=ms,
            hidden=n,
            due=crm.khata.due(id),
            entries=crm.khata.entries(id),
            replies=[dict(r, body=crm.khata.fill(r["body"], c)) for r in crm.khata.replies()],
            why=today and today["why"],
            draft=crm.draft(c, today["reason"] if today else "reply"),
            can_send=bool(crm.cloud) and window,
            events=db.all(
                "SELECT id,ts,member_id,what FROM events WHERE contact_id=? AND undone=0 ORDER BY id DESC LIMIT 8", id
            ),
        )

    @app.patch("/api/contacts/{id}")
    def patch(id: int, b: Patch, m=Depends(me)):
        c = need(id)
        f = b.model_dump(exclude_unset=True)
        words = f.pop("remind_text", None)
        was = f.pop("was", None) or {}
        for k in ("name", "stage", "says_paid", "problem", "needs_reply", "stop", "ignored"):
            if k in f and f[k] is None:
                raise HTTPException(400, f"{k} can't be empty")
        for k in was:
            if k in f and k in c and c[k] != was[k] and c[k] != f[k]:
                e = db.one(
                    "SELECT m.name FROM events e LEFT JOIN members m ON m.id=e.member_id WHERE e.contact_id=? ORDER BY e.id DESC LIMIT 1",
                    id,
                )
                raise HTTPException(
                    409, f"{(e and e['name']) or 'Something'} changed this just now. Take a look, then try again."
                )
        if f.get("ignored"):
            return dict(event=crm.ignore(id, m["id"]))
        if words:
            d = extract.when(words, datetime.fromtimestamp(clock(), extract.IST))
            if not d or d.timestamp() <= clock():
                raise HTTPException(400, "I couldn't read that date. Try “kal”, “friday 4pm” or “5 Jan”.")
            f["remind_at"] = d.timestamp()
        if "remind_at" in f:
            f.update(remind_note=None, needs_date=0)
        if f.get("phone"):
            f["phone"] = phone_or_400(f["phone"])
            o = db.one("SELECT name FROM contacts WHERE phone=? AND id<>?", f["phone"], id)
            if o:
                raise HTTPException(409, f"{o['name'] or 'Someone else'} already has that number")
        elif "phone" in f:
            f["phone"] = None
        if f.get("owner_id") and not db.one("SELECT 1 FROM members WHERE id=?", f["owner_id"]):
            raise HTTPException(400, "That teammate is not here any more")
        if f.get("stage") == "paid":
            f.setdefault("says_paid", False)
        if f.get("says_paid") is False:
            f["claimed"] = None
        for k in ("says_paid", "problem", "needs_reply", "stop"):
            if k in f:
                f[k] = int(f[k])
        what = (
            "Moved to " + STAGES[f["stage"]]
            if "stage" in f
            else "Reminder changed"
            if "remind_at" in f
            else "Problem solved"
            if f.get("problem") == 0
            else "Payment not received"
            if f.get("says_paid") == 0
            else "Details changed"
        )
        return dict(event=crm.change(id, what, m["id"], **f))

    @app.delete("/api/contacts/{id}")
    def delete(id: int, m=Depends(me)):
        need(id)
        db.run("PRAGMA secure_delete=ON")
        db.run("DELETE FROM contacts WHERE id=?", id)
        db.run("PRAGMA wal_checkpoint(TRUNCATE)")
        return dict(ok=True)

    @app.post("/api/contacts/{id}/note")
    def note(id: int, b: Text, m=Depends(me)):
        need(id)
        crm.note(id, b.text.strip(), m["id"])
        return dict(ok=True)

    def someone_replied(id, seen, m):
        """Two teammates answering the same customer is embarrassing; stop the second one once."""
        x = seen is not None and db.one(
            "SELECT t.name FROM messages x JOIN members t ON t.id=x.member_id WHERE x.contact_id=? AND x.id>? AND x.direction='out' AND x.member_id<>? LIMIT 1",
            id,
            seen,
            m["id"],
        )
        if x:
            raise HTTPException(409, f"{x['name']} already replied. Read it first, then send yours if it still helps.")

    @app.post("/api/paste")
    def paste(b: Paste, m=Depends(me)):
        """One forwarded or copied customer message: the quick daily way, no export needed."""
        if b.contact_id:
            id = need(b.contact_id)["id"]
        elif b.name.strip():
            id = crm.person(phone_or_400(b.phone) if b.phone else None, None, b.name.strip())["id"]
        else:
            raise HTTPException(400, "Say who wrote it")
        crm.add(
            [
                dict(
                    id="pst:" + secrets.token_hex(12),
                    contact_id=id,
                    ts=clock(),
                    body=b.text.strip(),
                    direction="in",
                    via="paste",
                )
            ]
        )
        return dict(id=id)

    @app.post("/api/contacts/{id}/send")
    def send(id: int, b: Text, m=Depends(me)):
        c = need(id)
        d = contact(id, m)
        someone_replied(id, b.seen, m)
        if not d["can_send"]:
            raise HTTPException(
                409,
                "WhatsApp only allows a direct reply within 24 hours of their last message. Open the chat in WhatsApp instead.",
            )
        try:
            wid = crm.cloud.send(b.text, c["phone"], c["user_id"])
        except wa.SendError as e:
            raise HTTPException(502, f"WhatsApp didn't accept it: {e}") from None
        except Exception:
            raise HTTPException(502, "Couldn't reach WhatsApp. Nothing was sent.") from None
        crm.add(
            [
                dict(
                    id=wid,
                    contact_id=id,
                    ts=clock(),
                    body=b.text,
                    direction="out",
                    member_id=m["id"],
                    via="api",
                    status="accepted",
                )
            ]
        )
        return dict(ok=True)

    @app.post("/api/contacts/{id}/open")
    def open_chat(id: int, b: Text, m=Depends(me)):
        """The free way: hand the text to the person's own WhatsApp and log it as a reply."""
        c = need(id)
        if not c["phone"]:
            raise HTTPException(400, "Add their phone number first")
        if sample.is_sample(c["phone"]):
            raise HTTPException(400, "This is a sample customer, so there is no chat to open.")
        someone_replied(id, b.seen, m)
        crm.remember_opened(id, b.text, m["id"])
        return dict(url=f"https://wa.me/{c['phone']}?text={quote(b.text)}")

    @app.post("/api/contacts/{id}/replied")
    def replied(id: int, b: Text, m=Depends(me)):
        need(id)
        crm.sent_by_hand(id, b.text, m["id"])
        return dict(ok=True)

    @app.post("/api/messages/{id}/label")
    def relabel(id: int, b: Relabel, m=Depends(me)):
        if not crm.relabel(id, b.label, m["id"]):
            raise HTTPException(404, "That message is gone")
        return dict(ok=True)

    @app.post("/api/events/{id}/undo")
    def undo(id: int, m=Depends(me)):
        if not crm.undo(id):
            raise HTTPException(404, "Already undone")
        return dict(ok=True)

    # --- imports and exports ---
    pending = {}  # a shared chat waits here, in memory only, until someone says which name is theirs

    def stash(data, filename, member):
        try:
            chat = wa.read_export(data, filename)
        except wa.ExportError as e:
            raise HTTPException(400, str(e)) from None
        if len(chat["senders"]) > 2:
            raise HTTPException(400, "This is a group chat. NoCapCRM reads one-to-one chats.")
        for k in [k for k, v in pending.items() if v[0] < clock()]:
            del pending[k]
        while len(pending) > 20:
            pending.pop(next(iter(pending)))
        t = secrets.token_urlsafe(12)
        pending[t] = (clock() + 900, member["id"], chat)
        return t

    def describe(t, member):
        p = pending.get(t)
        if not p or p[0] < clock() or p[1] != member["id"]:
            raise HTTPException(404, "That chat has expired. Share it again.")
        chat = p[2]
        names = [n for n in (crm.setting(f"me:{member['id']}"), crm.setting("business"), member["name"]) if n]
        mine = next((s for n in names for s in chat["senders"] if s.lower() == n.lower()), None)
        # The file is named after the customer, so the other sender must be us
        if not mine and chat["title"] in chat["senders"] and len(chat["senders"]) == 2:
            mine = next(s for s in chat["senders"] if s != chat["title"])
        return dict(token=t, title=chat["title"], senders=chat["senders"], count=len(chat["messages"]), me=mine)

    @app.post("/api/import")
    async def upload(file: UploadFile = File(...), m=Depends(me)):
        data = await file.read(MAX_UPLOAD + 1)
        if len(data) > MAX_UPLOAD:
            raise HTTPException(413, "That file is too big. Export the chat without media.")
        return describe(stash(data, file.filename or "", m), m)

    @app.get("/api/import/{t}")
    def waiting(t: str, m=Depends(me)):
        return describe(t, m)

    @app.post("/api/import/{t}")
    def finish(
        t: str,
        me_name: str = Form(..., alias="me"),
        phone: str = Form(""),
        name: str = Form("", max_length=120),
        same: str = Form("", pattern=r"^(new|\d+)?$"),
        m=Depends(me),
    ):
        info = describe(t, m)
        chat = pending[t][2]
        if me_name == "-" and len(info["senders"]) == 1:
            me_name = ""  # they wrote, we never answered
        elif me_name not in info["senders"]:
            raise HTTPException(400, "Pick which name is yours")
        try:
            id, n = crm.import_chat(
                chat, me_name, phone_or_400(phone) if phone.strip() else None, name.strip() or None, same or None
            )
        except SameName as e:
            return dict(
                ask=[
                    dict(id=c["id"], name=c["name"], phone=c["phone"], ask=c["ask"], stage=c["stage"])
                    for c in e.args[0]
                ]
            )
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        me_name and crm.setting(f"me:{m['id']}", me_name)
        pending.pop(t, None)
        return dict(id=id, added=n)

    @app.post("/share")
    async def share(req: Request):
        """Android share target: Export chat in WhatsApp, then pick NoCapCRM. Always asks before saving anything."""
        m = find_session(req)
        if not m:
            return RedirectResponse("/#signin", 303)
        form = await req.form(max_files=60)
        files = [f for f in form.getlist("chat") if hasattr(f, "filename")]
        text = form.get("text")
        if not files and isinstance(text, str) and text.strip():
            return RedirectResponse("/#paste=" + quote(text.strip()[:4000]), 303)
        f = next((f for f in files if (f.filename or "").lower().endswith((".txt", ".zip"))), None)
        if not f:
            return RedirectResponse("/#sharefail", 303)
        data = await f.read(MAX_UPLOAD + 1)
        try:
            return (
                RedirectResponse("/#import=" + stash(data, f.filename, m), 303)
                if len(data) <= MAX_UPLOAD
                else RedirectResponse("/#sharefail", 303)
            )
        except HTTPException:
            return RedirectResponse("/#sharefail", 303)

    def tsv(rows, name, delim=","):
        o = io.StringIO()
        w = csv.writer(o, delimiter=delim)
        # A leading = + - @ would run as a formula when opened in Excel
        for r in rows:
            w.writerow(["'" + x if isinstance(x, str) and x[:1] in "=+-@\t\r" and x[:1] else x for x in r])
        return PlainTextResponse(
            "\ufeff" + o.getvalue(),
            headers={"Content-Disposition": f"attachment; filename={name}"},
            media_type="text/csv",
        )

    @app.get("/api/export.csv")
    def export(m=Depends(me)):
        def day(t):
            return datetime.fromtimestamp(t, extract.IST).strftime("%Y-%m-%d") if t else ""

        rows = db.all(
            "SELECT c.*,m.name AS owner FROM contacts c LEFT JOIN members m ON m.id=c.owner_id ORDER BY c.name"
        )
        return tsv(
            [
                [
                    "Name",
                    "Phone",
                    "Stage",
                    "Current order",
                    "Owes",
                    "Looked after by",
                    "Follow up",
                    "Last asked",
                    "Last message",
                ]
            ]
            + [
                [
                    c["name"],
                    c["phone"],
                    STAGES[c["stage"]],
                    c["amount"],
                    max(0, crm.khata.due(c["id"])) or None,
                    c["owner"],
                    day(c["remind_at"]),
                    c["ask"],
                    day(max(c["last_in"] or 0, c["last_out"] or 0)),
                ]
                for c in rows
            ],
            "nocapcrm-people.csv",
        )

    @app.get("/api/corrections.tsv")
    def corrections(m=Depends(me)):
        return PlainTextResponse(
            "".join(
                f"{r['label']}\t{re.sub(r'\\s+', ' ', r['body'])}\n"
                for r in db.all("SELECT label,body FROM messages WHERE corrected=1 AND body<>''")
            )
        )

    # --- WhatsApp Cloud API ---
    @app.get("/webhook")
    def verify(req: Request):
        q = req.query_params
        want = env.get("WA_VERIFY_TOKEN")
        if (
            want
            and q.get("hub.mode") == "subscribe"
            and hmac.compare_digest(q.get("hub.verify_token", "").encode(), want.encode())
        ):
            return PlainTextResponse(q.get("hub.challenge", ""))
        raise HTTPException(403)

    def process(events):
        team = {m["phone"]: m["id"] for m in db.all("SELECT id,phone FROM members")}
        batch = []
        for e in events:
            if e.get("own") and env.get("WA_PHONE_ID") and e["own"] != env["WA_PHONE_ID"]:
                continue
            if e["kind"] == "contact":
                if e["phone"] in team or not (e["phone"] or e["user_id"]):
                    continue
                crm.history.learn_name(e["phone"], e["user_id"], e["name"], keep=bool(line and line.syncing()))
            elif e["kind"] == "status":
                db.run(
                    "UPDATE messages SET status=? WHERE wa_id=? AND via='api' AND coalesce(status,'')<>'read'",
                    e["status"],
                    e["id"],
                )
            elif e["phone"] in team:
                if e["direction"] == "in" and not e["history"] and crm.cloud:
                    if db.run("INSERT OR IGNORE INTO settings VALUES(?,?)", "cmd:" + e["id"], str(clock())).rowcount:
                        try:
                            crm.cloud.send(crm.command(e["body"], team[e["phone"]]), e["phone"], None)
                        except Exception as x:
                            print("Could not answer a teammate:", x, flush=True)
            else:
                batch.append(dict(e, via="history" if e["history"] else "webhook"))
        live = [e for e in batch if not e["history"]]
        old = [e for e in batch if e["history"]]
        if live:
            crm.add(live)
        if old:
            crm.history.add(old)

    app.state.receive, app.state.session = process, find_session
    app.state.setup, app.state.login, app.state.pin_ok = setup, login, knows_pin
    app.state.check_pin = check_pin

    @app.post("/webhook")
    async def webhook(req: Request):
        secret = env.get("WA_APP_SECRET")
        if not secret:
            raise HTTPException(503, "WA_APP_SECRET is not set")
        raw = await req.body()
        if not wa.signed(secret, raw, req.headers.get("x-hub-signature-256")):
            raise HTTPException(403)
        try:
            events = wa.parse(json.loads(raw))
        except (ValueError, AttributeError, TypeError, KeyError):
            raise HTTPException(400) from None
        # Stored before answering 200: if this fails, WhatsApp sends the webhook again
        from starlette.concurrency import run_in_threadpool

        await run_in_threadpool(process, events)
        return dict(ok=True)

    @app.get("/health")
    def health():
        return dict(ok=True, model=crm.brain.name)

    @app.get("/{path:path}")
    def files(path: str):
        return web_file(path)

    return app
