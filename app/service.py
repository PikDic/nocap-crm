"""Many shops on one server, each connected to its own WhatsApp Business number.

Every shop has its own database file and its own copy of the app from main.py, so no query can reach another shop's
customers. What the shops share is only: who may sign in where, which number is whose, and webhooks waiting their turn.

Run: uvicorn app.service:app --factory
"""

import hmac
import json
import os
import re
import secrets
import sys
import threading
import time
from collections import OrderedDict
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from types import SimpleNamespace

from cryptography.fernet import Fernet
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from . import brain, main
from . import whatsapp as wa
from .db import DB
from .numbers import ADDED, SCHEMA, ConnectError, Graph, Line, Numbers, alone
from .words import DAY

NEEDED = ("META_APP_ID", "META_APP_SECRET", "META_CONFIG_ID", "META_VERIFY_TOKEN", "TOKEN_KEY", "SIGNUP_CODE")
# Paths answered here. Everything else goes to the shop named in the cookie, which checks the session itself
FRONT = {"/api/setup", "/api/login", "/connect", "/api/connect", "/api/close-shop", "/webhook", "/health"}
SHOPS_OPEN = 200  # kept in memory; the rest are opened when needed
IDLE = 3600
FACEBOOK = "https://*.facebook.com https://*.facebook.net"


class Code(BaseModel):
    code: str = Field(min_length=1, max_length=2000)
    waba_id: str | None = Field(None, pattern=r"^\d{1,40}$")
    phone_number_id: str | None = Field(None, pattern=r"^\d{1,40}$")


class Login(main.Login):
    shop: str | None = Field(None, max_length=16)


class Gone(Exception):
    """The shop was closed."""


class Goodbye(BaseModel):
    pin: str = Field(max_length=12)


class Service:
    def __init__(self, env=os.environ, clock=time.time, reader=None, worker=True):
        missing = [k for k in NEEDED if not env.get(k)]
        if missing:
            raise SystemExit(f"Set {', '.join(missing)} first. The README says where each one comes from.")
        self.env, self.clock, self.worker = env, clock, worker
        self.folder = Path(env.get("DATA_DIR", "data"))
        (self.folder / "shops").mkdir(parents=True, exist_ok=True)
        self.db = DB(str(self.folder / "service.db"), SCHEMA, ADDED)
        self.reader = reader or brain.load(env.get("MODEL_DIR", str(main.WEB.parent / "model")))
        self.open, self.lock = OrderedDict(), threading.RLock()
        self.graph = Graph(
            env["META_APP_ID"],
            env["META_APP_SECRET"],
            env.get("GRAPH_URL", "https://graph.facebook.com"),
            env.get("WA_API_VERSION", "v26.0"),
        )
        self.numbers = Numbers(self.db, self.graph, env["TOKEN_KEY"], self.shop, self.visit, clock)
        self.wrong_codes = []
        self.approved = env.get("META_APPROVED") == "1"
        self.stop = threading.Event()
        self.wake = threading.Event()
        self.front = self.build_front()

    # --- shops ------------------------------------------------------------------------------------------------
    def path(self, shop_id):
        return self.folder / "shops" / f"{shop_id}.db"

    def exists(self, shop_id):
        return bool(
            shop_id
            and re.fullmatch(r"[a-f0-9]{16}", shop_id)
            and self.db.one("SELECT 1 FROM shops WHERE id=?", shop_id)
        )

    def shop(self, shop_id, stay=True):
        """The shop's own app, opened on first use."""
        with self.lock:
            if shop_id not in self.open:
                if not self.exists(shop_id):  # closed a moment ago; opening it would leave an empty file behind
                    raise Gone
                env = dict(DB_PATH=str(self.path(shop_id)), SETUP_CODE=self.env["SIGNUP_CODE"])
                app = main.create(env, self.clock, reader=self.reader, line=Line(self.numbers, shop_id, self.approved))
                app.state.busy = app.state.visits = app.state.used = 0
                self.numbers.attach(shop_id, app)
                app.state.crm.tidy()
                self.open[shop_id] = app
            app = self.open[shop_id]
            if stay:
                app.state.used = self.clock()
            self.open.move_to_end(shop_id)
            for id in [i for i, a in self.open.items() if i != shop_id and self.idle(a)]:
                if len(self.open) > SHOPS_OPEN:
                    self.open.pop(id).state.crm.db.close()
            return app

    def idle(self, app):
        return not app.state.busy and not app.state.visits and self.clock() - app.state.used > IDLE

    @contextmanager
    def visit(self, shop_id):
        """For background work: doesn't count as use, and closes the shop again if nobody else has it open."""
        with self.lock:
            app = self.shop(shop_id, stay=False)
            app.state.visits += 1
        try:
            yield app
        finally:
            with self.lock:
                app.state.visits -= 1
                if not app.state.used and self.idle(app) and self.open.get(shop_id) is app:
                    self.open.pop(shop_id).state.crm.db.close()

    def new_shop(self):
        id = secrets.token_hex(8)
        self.db.run("INSERT INTO shops VALUES(?,?)", id, self.clock())
        return id

    def drop_shop(self, shop_id):
        with self.lock:
            app = self.open.pop(shop_id, None)
            if app:
                app.state.crm.db.close()
            with self.db:
                self.db.run("DELETE FROM inbox WHERE number IN (SELECT id FROM numbers WHERE shop_id=?)", shop_id)
                self.db.run("DELETE FROM shops WHERE id=?", shop_id)
            for end in ("", "-wal", "-shm"):
                Path(f"{self.path(shop_id)}{end}").unlink(missing_ok=True)

    def name(self, shop_id):
        crm = self.shop(shop_id).state.crm
        first = crm.db.one("SELECT name FROM members ORDER BY id LIMIT 1")
        return crm.setting("business") or f"{first['name']}'s shop"

    def note_team(self, shop_id):
        """Keep the sign-in list equal to the shop's team."""
        phones = [m["phone"] for m in self.shop(shop_id).state.crm.db.all("SELECT phone FROM members")]
        with self.db:
            self.db.run("DELETE FROM people WHERE shop_id=?", shop_id)
            for p in phones:
                self.db.run("INSERT INTO people VALUES(?,?)", p, shop_id)

    # --- background work --------------------------------------------------------------------------------------
    def run(self):
        last_look = last_tidy = 0
        while not self.stop.is_set():
            self.wake.wait(5)
            self.wake.clear()
            with alone("Working through webhooks"):
                self.numbers.work()
            if self.clock() - last_look > 60:
                last_look = self.clock()
                with alone("Catching up"):
                    self.numbers.catch_up()
            if self.clock() - last_tidy > 6 * 3600:
                last_tidy = self.clock()
                with alone("Tidying"):
                    self.tidy()

    def tidy(self):
        """Message text must go on time even if nobody opens the shop."""
        with alone("Tidying failed webhooks"):
            self.numbers.tidy()
        for s in self.db.all("SELECT id FROM shops"):
            with alone(f"Tidying {s['id']}"), self.visit(s["id"]) as app:
                app.state.crm.tidy()

    # --- requests ---------------------------------------------------------------------------------------------
    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            return await self.front(scope, receive, send)
        path = scope.get("path", "")
        ours = path in FRONT
        shop_id = None if ours else Request(scope).cookies.get("nocap_shop")
        if ours or not await run_in_threadpool(self.exists, shop_id):
            return await self.front(scope, receive, send)
        try:
            app = await run_in_threadpool(self.shop, shop_id)
        except Gone:
            return await self.front(scope, receive, send)
        app.state.busy += 1
        try:
            await app(scope, receive, send)
        finally:
            app.state.busy -= 1
        if path.startswith("/api/members"):
            await run_in_threadpool(self.note_team, shop_id)

    def build_front(self):
        @asynccontextmanager
        async def life(app):
            thread = threading.Thread(target=self.run, daemon=True)
            if self.worker:
                thread.start()
            yield
            self.stop.set()
            self.wake.set()
            if self.worker:
                await run_in_threadpool(thread.join, 30)

        sdk = self.env.get("META_SDK_URL", "https://connect.facebook.net/en_US/sdk.js")
        # Facebook's script runs on this one page only, away from every page that shows customers
        connect_csp = (
            f"default-src 'self'; script-src 'self' {sdk}; connect-src 'self' {FACEBOOK}; frame-src {FACEBOOK}; "
            f"img-src 'self' data: {FACEBOOK}; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        )
        app = FastAPI(lifespan=life, docs_url=None, redoc_url=None, openapi_url=None)
        main.add_headers(app, lambda path: connect_csp if path == "/connect" else main.CSP)

        def me(req: Request):
            shop_id = req.cookies.get("nocap_shop")
            try:
                m = self.exists(shop_id) and self.shop(shop_id).state.session(req)
            except Gone:
                m = None
            if not m:
                raise HTTPException(401, "Please sign in")
            return dict(m, shop=shop_id)

        def enter(req, resp, shop_id):
            resp.set_cookie(
                "nocap_shop", shop_id, max_age=60 * DAY, httponly=True, samesite="strict", secure=main.is_https(req)
            )

        # --- opening a shop and signing in ---
        @app.post("/api/setup")
        def setup(b: main.Setup, req: Request, resp: Response):
            hour_ago = self.clock() - 3600
            self.wrong_codes = [t for t in self.wrong_codes if t > hour_ago]
            if len(self.wrong_codes) >= 30:
                raise HTTPException(429, "Too many wrong codes. Try again in an hour.")
            if not hmac.compare_digest(b.code.strip().encode(), self.env["SIGNUP_CODE"].encode()):
                self.wrong_codes.append(self.clock())
                raise HTTPException(403, "That code is wrong. Ask whoever runs this service for it.")
            if not wa.phone(b.phone):
                raise HTTPException(400, "That phone number doesn't look right")
            shop_id = self.new_shop()
            try:
                self.shop(shop_id).state.setup(b, req, resp)
                self.note_team(shop_id)
            except Exception:
                self.drop_shop(shop_id)
                raise
            enter(req, resp, shop_id)
            return dict(ok=True)

        @app.post("/api/login")
        def login(b: Login, req: Request, resp: Response):
            """A phone number can be on more than one team; the PIN decides which, and the person does if it opens several."""
            phone = wa.phone(b.phone) or ""
            shops = [r["shop_id"] for r in self.db.all("SELECT shop_id FROM people WHERE phone=?", phone)]
            fits = [id for id in shops if self.shop(id).state.pin_ok(b.phone, b.pin)]
            if b.shop in fits:
                fits = [b.shop]
            if len(fits) > 1:
                return dict(ok=False, choose=[dict(id=id, name=self.name(id)) for id in fits])
            if fits:
                self.shop(fits[0]).state.login(b, req, resp)
                enter(req, resp, fits[0])
                return dict(ok=True)
            wrong = HTTPException(401, "Phone number or PIN is wrong")
            for id in shops:  # counts the wrong try, and locks after five
                try:
                    self.shop(id).state.login(b, req, resp)
                except HTTPException as e:
                    wrong = e
            if not shops:
                main.pin_hash(b.pin, "x" * 24)  # as slow as a real check, so it doesn't tell who has an account
            raise wrong

        # --- connecting WhatsApp ---
        @app.get("/connect")
        def connect_page():
            return FileResponse(main.WEB / "connect.html", headers={"Cache-Control": "no-cache"})

        @app.get("/api/connect")
        def how(m=Depends(me)):
            meta = dict(
                app_id=self.env["META_APP_ID"],
                config_id=self.env["META_CONFIG_ID"],
                version=self.graph.version,
                sdk=sdk,
                approved=self.approved,
            )
            crm = self.shop(m["shop"]).state.crm
            people = crm.db.one("SELECT count(*) n FROM contacts WHERE ignored=0")["n"]
            return dict(meta, line=Line(self.numbers, m["shop"]).status(), people=people, today=len(crm.today()))

        @app.post("/api/connect")
        def connect(b: Code, m=Depends(me)):
            try:
                self.numbers.connect(m["shop"], b.code, b.waba_id, b.phone_number_id)
            except ConnectError as e:
                raise HTTPException(400, str(e)) from None
            self.wake.set()
            return Line(self.numbers, m["shop"]).status()

        @app.delete("/api/connect")
        def disconnect(m=Depends(me)):
            try:
                self.numbers.disconnect(m["shop"])
            except ConnectError as e:
                raise HTTPException(502, str(e)) from None
            return dict(ok=True)

        @app.post("/api/close-shop")
        def close_shop(b: Goodbye, resp: Response, m=Depends(me)):
            """Everything about the shop, gone for good."""
            try:
                self.shop(m["shop"]).state.check_pin(m["phone"], b.pin)
            except HTTPException as e:  # 401 would send a signed-in person to the sign-in page
                raise HTTPException(429 if e.status_code == 429 else 403, e.detail) from None
            try:
                self.numbers.disconnect(m["shop"])
            except ConnectError as e:
                raise HTTPException(502, str(e)) from None
            self.drop_shop(m["shop"])
            resp.delete_cookie("nocap")
            resp.delete_cookie("nocap_shop")
            return dict(ok=True)

        # --- Meta's webhooks, for every shop ---
        @app.get("/webhook")
        def verify(req: Request):
            q = req.query_params
            right = hmac.compare_digest(q.get("hub.verify_token", "").encode(), self.env["META_VERIFY_TOKEN"].encode())
            if q.get("hub.mode") != "subscribe" or not right:
                raise HTTPException(403)
            return PlainTextResponse(q.get("hub.challenge", ""))

        @app.post("/webhook")
        async def webhook(req: Request):
            raw = await req.body()
            if not wa.signed(self.env["META_APP_SECRET"], raw, req.headers.get("x-hub-signature-256")):
                raise HTTPException(403)
            try:
                await run_in_threadpool(self.numbers.receive, raw)
            except (json.JSONDecodeError, AttributeError, TypeError):
                raise HTTPException(400) from None
            self.wake.set()
            return dict(ok=True)

        @app.get("/health")
        def health():
            return dict(ok=True, model=self.reader.name, **self.numbers.counts())

        # --- before signing in ---
        @app.get("/api/me")
        def stranger():
            return dict(signed_in=False, fresh=False, signup=True)

        @app.get("/{path:path}")
        def files(path: str):
            if path.startswith("api/"):
                raise HTTPException(401, "Please sign in")
            return main.web_file(path)

        return app


def app():
    return Service()


if __name__ == "__main__":
    if sys.argv[1:] == ["retry"]:  # safe while the service is running
        file = Path(os.environ.get("DATA_DIR", "data")) / "service.db"
        if not file.exists():
            raise SystemExit(f"There is no {file}. Set DATA_DIR to the service's data folder.")
        print(Numbers.retry(SimpleNamespace(db=DB(str(file), SCHEMA, ADDED))), "failed webhooks will be tried again")
    else:
        print(Fernet.generate_key().decode())
