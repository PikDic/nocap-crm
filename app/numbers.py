"""Connecting a shop's own WhatsApp Business number, and everything that then arrives for it.

The shop keeps using WhatsApp on the phone as before ("coexistence"). In Meta's words this is Embedded Signup for
WhatsApp Business app users: swap a code for a token, subscribe, then ask once for contacts and once for past chats,
within 24 hours. Every webhook is stored, encrypted, before Meta gets its answer, and worked through afterwards.
"""

import hashlib
import hmac
import json
import logging
import threading
from contextlib import contextmanager

import httpx
from cryptography.fernet import Fernet, InvalidToken

from . import whatsapp as wa
from .crm import KEEP_TEXT
from .words import DAY

logging.getLogger("httpx").setLevel(logging.WARNING)  # its info lines contain addresses with the app secret in them

SYNC_WINDOW = DAY
TRIES = 8
DECLINED = 2593109
WHY_OFF = dict(
    PRIMARY_INACTIVITY="WhatsApp disconnected it because the phone wasn't used for about 14 days.",
    CHANGE_NUMBER="The number was changed on the phone.",
    USER_RE_REGISTERED="WhatsApp was set up again on a phone.",
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS shops(id TEXT PRIMARY KEY, created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS people(phone TEXT NOT NULL, shop_id TEXT NOT NULL REFERENCES shops(id) ON DELETE CASCADE, PRIMARY KEY(phone, shop_id));
CREATE TABLE IF NOT EXISTS numbers(
  id TEXT PRIMARY KEY, waba_id TEXT NOT NULL, shop_id TEXT UNIQUE NOT NULL REFERENCES shops(id) ON DELETE CASCADE, display TEXT NOT NULL,
  token BLOB, state TEXT NOT NULL, why TEXT, joined REAL NOT NULL, contacts_at REAL, history_at REAL, history TEXT NOT NULL DEFAULT 'waiting', progress INTEGER DEFAULT 0, names_gone INTEGER DEFAULT 0, subscribed_at REAL);
CREATE TABLE IF NOT EXISTS inbox(id INTEGER PRIMARY KEY, number TEXT, body BLOB NOT NULL, tries INTEGER DEFAULT 0, next_at REAL NOT NULL, came REAL);
"""
ADDED = (
    ("numbers", "names_gone INTEGER DEFAULT 0"),
    ("numbers", "subscribed_at REAL"),
    ("inbox", "number TEXT"),
    ("inbox", "came REAL"),
)
# numbers.state: on | expired (the token died, chats may still arrive) | off
# inbox: a row with TRIES tries has failed. It stays, encrypted, until somebody retries it, the shop is closed or KEEP_TEXT is over
# numbers.history: waiting | coming | done | declined | missed


@contextmanager
def alone(what):
    """One shop's trouble must not stop the work for the others."""
    try:
        yield
    except Exception as e:
        print(f"{what} failed: {type(e).__name__}", flush=True)  # the type only: the text can quote a customer


class ConnectError(Exception):
    """Something the shop owner can read and act on."""


class GraphError(Exception):
    def __init__(self, message, code=None, temporary=False):
        super().__init__(message)
        self.code, self.temporary = code, temporary


class Graph:
    """The few Graph API calls that connecting needs."""

    def __init__(self, app_id, app_secret, base="https://graph.facebook.com", version="v26.0"):
        self.app_id, self.app_secret, self.base, self.version = app_id, app_secret, base, version

    def call(self, method, path, token=None, params=None, body=None):
        params = dict(params or {})
        if token:  # proves that the call comes from our server and not from someone who got hold of the token
            params["appsecret_proof"] = hmac.new(self.app_secret.encode(), token.encode(), hashlib.sha256).hexdigest()
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        try:
            r = httpx.request(
                method, f"{self.base}/{self.version}/{path}", params=params, json=body, headers=headers, timeout=20
            )
            data = r.json()
        except (httpx.HTTPError, ValueError):
            raise GraphError("WhatsApp didn't answer", temporary=True) from None  # no details: they'd hold the address
        if r.status_code >= 300:
            e = data.get("error") if isinstance(data, dict) else None
            e = e if isinstance(e, dict) else {}
            busy = r.status_code >= 500 or r.status_code == 429 or bool(e.get("is_transient"))
            raise GraphError(e.get("message") or f"WhatsApp answered {r.status_code}", e.get("code"), busy)
        return data

    def token_for(self, code):
        q = dict(client_id=self.app_id, client_secret=self.app_secret, code=code)
        return self.call("GET", "oauth/access_token", params=q)["access_token"]

    def accounts(self, token):
        """The WhatsApp accounts this token may manage."""
        q = dict(input_token=token, access_token=f"{self.app_id}|{self.app_secret}")
        scopes = self.call("GET", "debug_token", params=q)["data"].get("granular_scopes", [])
        return list(
            dict.fromkeys(t for s in scopes if s["scope"].startswith("whatsapp") for t in s.get("target_ids", []))
        )

    def phones(self, waba, token):
        q = dict(fields="id,display_phone_number,verified_name,is_on_biz_app,platform_type")
        return self.call("GET", f"{waba}/phone_numbers", token, q)["data"]

    def subscribe(self, waba, token, on=True):
        self.call("POST" if on else "DELETE", f"{waba}/subscribed_apps", token)

    def ask_for(self, kind, number, token):
        self.call("POST", f"{number}/smb_app_data", token, body=dict(messaging_product="whatsapp", sync_type=kind))


class Numbers:
    """Which number belongs to which shop. `shop(id)` gives that shop's app; `visit(id)` does too, for a moment, without keeping it open."""

    def __init__(self, db, graph, key, shop, visit, clock):
        self.db, self.graph, self.shop, self.visit, self.clock = db, graph, shop, visit, clock
        self.box = Fernet(key)
        self.check_key()
        self.connecting = threading.Lock()

    def seal(self, text):
        return self.box.encrypt(text.encode())

    def unseal(self, blob):
        return self.box.decrypt(blob).decode()

    def check_key(self):
        """Stop at the door when TOKEN_KEY isn't the one this data was written with, before anything is lost."""
        tokens = [r["token"] for r in self.db.all("SELECT token FROM numbers WHERE token IS NOT NULL")]
        waiting = [r["body"] for r in self.db.all("SELECT body FROM inbox ORDER BY id DESC LIMIT 20")]
        if not all(map(self.opens, tokens)) or (waiting and not any(map(self.opens, waiting))):
            raise SystemExit(
                "TOKEN_KEY is not the key this data was saved with. Put the old key back. Nothing was changed."
            )

    def opens(self, blob):
        try:
            return bool(self.unseal(blob))
        except InvalidToken:
            return False

    def of(self, shop_id):
        return self.db.one("SELECT * FROM numbers WHERE shop_id=?", shop_id)

    # --- connecting -----------------------------------------------------------------------------------------
    def connect(self, shop_id, code, waba=None, number=None):
        """Called by a signed-in teammate's browser when Meta's window closes. The code lives 30 seconds.

        `waba` and `number` come from the browser, so they only pick among what the token itself can reach.
        """
        try:
            token = self.graph.token_for(code)
            waba, phone = self._choose(token, waba, number)
        except GraphError as e:
            raise ConnectError(f"WhatsApp didn't accept the connection: {e}. Please try again.") from None
        if not phone.get("is_on_biz_app"):
            raise ConnectError(
                "This number isn't used in the WhatsApp Business app. Open the app on your phone first, then connect that number."
            )
        with self.connecting:  # saved first, because a message can arrive the moment we subscribe
            before = self.of(shop_id)
            n = self._save(shop_id, token, waba, phone)
            try:
                self.graph.subscribe(waba, token)
            except GraphError as e:
                self._put_back(n, before)
                raise ConnectError(f"WhatsApp wouldn't send us messages: {e}. Please try again.") from None
            self.db.update("numbers", n["id"], subscribed_at=self.clock())
        self.attach(shop_id)
        crm = self.shop(shop_id).state.crm
        if not crm.setting("business") and phone.get("verified_name"):
            crm.setting("business", phone["verified_name"][:80])
        self.ask_for_past(self.of(shop_id))

    def _choose(self, token, waba, number):
        allowed = self.graph.accounts(token)
        if waba and waba not in allowed:
            raise ConnectError("That WhatsApp account didn't come from this sign-up. Please try again.")
        found = [(w, p) for w in ([waba] if waba else allowed) for p in self.graph.phones(w, token)]
        if number:
            found = [x for x in found if x[1]["id"] == number]
        if len(found) > 1:
            found = [x for x in found if x[1].get("is_on_biz_app")]
        if len(found) != 1:
            why = "has more than one number on it" if found else "has no number we can use"
            raise ConnectError(f"The WhatsApp account you picked {why}. Please try again and pick one number.")
        return found[0]

    def _save(self, shop_id, token, waba, phone):
        with self.db:
            other = self.db.one("SELECT * FROM numbers WHERE id=?", phone["id"])
            if other and other["shop_id"] != shop_id and other["state"] != "off":
                raise ConnectError("This number is already connected to another shop here. Disconnect it there first.")
            mine = self.of(shop_id)
            if mine and mine["id"] != phone["id"] and mine["state"] != "off":
                raise ConnectError(f"This shop is already connected to {mine['display']}. Disconnect that first.")
            # Signing in again after a dead token: chats kept arriving, so nothing needs to be fetched twice
            again = mine if mine and mine["id"] == phone["id"] and mine["state"] == "expired" else {}
            self.db.run("DELETE FROM numbers WHERE id=? OR shop_id=?", phone["id"], shop_id)
            self.db.run(
                "INSERT INTO numbers(id,waba_id,shop_id,display,token,state,joined,contacts_at,history_at,history,progress) VALUES(?,?,?,?,?,'on',?,?,?,?,?)",
                phone["id"], waba, shop_id, phone["display_phone_number"], self.seal(token), self.clock(),
                again.get("contacts_at"), again.get("history_at"), again.get("history", "waiting"), again.get("progress", 0),
            )  # fmt: skip
            return self.of(shop_id)

    def _put_back(self, n, before):
        """Connecting didn't finish. A number that was still getting chats before this must go on getting them."""
        if before and before["id"] == n["id"] and before["state"] != "off":
            keep = ["waba_id", "token", "state", "joined", "contacts_at", "history_at", "subscribed_at"]
            if before["state"] == "on":
                keep += ["history", "progress"]
            # Unless WhatsApp told us in the meantime that the number was removed
            up = {k: before[k] for k in keep}
            self.db.run(
                f"UPDATE numbers SET {','.join(k + '=?' for k in up)} WHERE id=? AND state<>'off'",
                *up.values(),
                n["id"],
            )
        else:
            self.db.update("numbers", n["id"], state="off", token=None, why="Connecting didn't finish.")
        self.attach(n["shop_id"])

    def attach(self, shop_id, app=None):
        """Give the shop's CRM its own number to send from, or take it away."""
        crm = (app or self.shop(shop_id)).state.crm
        n = self.of(shop_id)
        on = bool(n and n["state"] == "on")
        crm.linked = bool(n and n["state"] != "off")
        crm.cloud = None
        if on:
            expired = lambda: self.expired(n["id"])  # noqa: E731
            crm.cloud = wa.Cloud(self.unseal(n["token"]), n["id"], self.graph.version, self.graph.base, expired)

    def expired(self, id):
        n = self.db.one("SELECT * FROM numbers WHERE id=? AND state='on'", id)
        if n:
            self.db.update("numbers", id, state="expired", token=None)
            self.attach(n["shop_id"])

    def turned_off(self, n, why):
        self.db.update("numbers", n["id"], state="off", token=None, why=why)
        self.attach(n["shop_id"])

    def disconnect(self, shop_id):
        """From our side. The owner also has to disconnect in the app, which the page tells them."""
        with self.connecting:
            n = self.of(shop_id)
            if not n or n["state"] == "off":
                return
            # The subscription is for the whole WhatsApp account, and another shop here may use a number on it
            shared = self.db.one(
                "SELECT 1 FROM numbers WHERE waba_id=? AND id<>? AND state<>'off'", n["waba_id"], n["id"]
            )
            if n["token"] and not shared:
                try:
                    self.graph.subscribe(n["waba_id"], self.unseal(n["token"]), on=False)
                except GraphError as e:
                    if e.temporary:
                        raise ConnectError("WhatsApp didn't answer. Please try again in a minute.") from None
            self.turned_off(n, "You disconnected it.")

    # --- contacts and past chats, once each, within a day -------------------------------------------------------
    def ask_for_past(self, n):
        """Safe to call again and again: it asks only for what hasn't been asked for yet."""
        for kind, field in (("smb_app_state_sync", "contacts_at"), ("history", "history_at")):
            if n["state"] != "on" or n[field]:
                continue
            if self.clock() - n["joined"] > SYNC_WINDOW:
                if kind == "history" and n["history"] == "waiting":
                    self.db.update("numbers", n["id"], history="missed")
                continue
            try:
                self.graph.ask_for(kind, n["id"], self.unseal(n["token"]))
            except GraphError as e:
                if e.code == 190:
                    return self.expired(n["id"])
                if e.temporary:
                    continue  # catch_up() asks again
                print(f"WhatsApp refused {kind}: {e}", flush=True)
                if kind == "history":
                    self.db.run("UPDATE numbers SET history='missed' WHERE id=? AND history='waiting'", n["id"])
            self.db.update("numbers", n["id"], **{field: self.clock()})

    def catch_up(self):
        """Every minute or so: finish what a restart or a bad connection interrupted."""
        now = self.clock()
        for n in self.db.all("SELECT * FROM numbers WHERE state='on' AND subscribed_at IS NULL"):
            with alone(f"Subscribing {n['shop_id']}"):
                self.finish_subscribing(n["id"])
        for n in self.db.all(
            "SELECT * FROM numbers WHERE state='on' AND subscribed_at IS NOT NULL AND (contacts_at IS NULL OR history_at IS NULL)"
        ):
            with alone(f"Asking for past chats of {n['shop_id']}"):
                self.ask_for_past(n)
        for n in self.db.all("SELECT * FROM numbers WHERE history IN ('waiting','coming') AND history_at<?", now - DAY):
            # Accepted, then silence. What did arrive is kept; say so instead of showing a bar that never fills
            self.db.update("numbers", n["id"], history="done" if n["history"] == "coming" else "missed")
        for n in self.db.all(
            "SELECT * FROM numbers WHERE names_gone=0 AND joined<? AND history NOT IN ('waiting','coming')", now - DAY
        ):
            with alone(f"Forgetting names of {n['shop_id']}"), self.visit(n["shop_id"]) as app:
                app.state.crm.history.forget_names()
                self.db.update("numbers", n["id"], names_gone=1)

    def finish_subscribing(self, id):
        """The server stopped between saving a number and subscribing: it says "on", but nothing would arrive."""
        with self.connecting:  # so this never meets a connect that is still running
            n = self.db.one("SELECT * FROM numbers WHERE id=? AND state='on' AND subscribed_at IS NULL", id)
            if not n:
                return
            try:
                self.graph.subscribe(n["waba_id"], self.unseal(n["token"]))
                self.db.update("numbers", id, subscribed_at=self.clock())
            except GraphError as e:
                if e.code == 190:
                    self.expired(id)
                elif not e.temporary:
                    self.turned_off(n, "Connecting didn't finish.")

    # --- webhooks ---------------------------------------------------------------------------------------------
    def receive(self, raw):
        """Store what is ours, one row per change, and return at once: history arrives as many big webhooks."""
        rows = []
        for entry in json.loads(raw).get("entry", []):
            for change in entry.get("changes", []):
                number = change.get("value", {}).get("metadata", {}).get("phone_number_id")
                known = number and self.db.one("SELECT 1 FROM numbers WHERE id=? AND state<>'off'", number)
                if known or change.get("field") == "account_update":
                    rows.append((number, self.seal(json.dumps(dict(entry, changes=[change])))))
        now = self.clock()
        with self.db:
            for number, body in rows:
                self.db.run("INSERT INTO inbox(number,body,next_at,came) VALUES(?,?,?,?)", number, body, now, now)

    def counts(self):
        r = self.db.one("SELECT count(*) n, coalesce(sum(tries>=?),0) failed FROM inbox", TRIES)
        return dict(waiting=r["n"] - r["failed"], failed=r["failed"])

    def tidy(self):
        """A failed webhook holds a customer's words, so it may not outlive the text we promise to delete."""
        gone = self.db.run(
            "DELETE FROM inbox WHERE tries>=? AND coalesce(came,next_at)<?", TRIES, self.clock() - KEEP_TEXT
        ).rowcount
        if gone:
            print(f"Deleted {gone} failed webhooks that were older than {KEEP_TEXT // DAY} days", flush=True)

    def retry(self):
        """Put the webhooks that were given up on back in the queue."""
        return self.db.run("UPDATE inbox SET tries=0, next_at=0 WHERE tries>=?", TRIES).rowcount

    def work(self):
        """Handle everything that is due. Returns how many were handled."""
        count = 0
        due = "SELECT * FROM inbox WHERE next_at<=? AND tries<? ORDER BY id LIMIT 1"
        while row := self.db.one(due, self.clock(), TRIES):
            try:
                self.handle(json.loads(self.unseal(row["body"])))
            except Exception as e:
                tries = row["tries"] + 1
                # The type only: an error text can quote a customer's message
                print(f"Webhook {row['id']} failed, try {tries}: {type(e).__name__}", flush=True)
                self.db.update("inbox", row["id"], tries=tries, next_at=self.clock() + min(3600, 5 * 4**tries))
                continue
            self.db.run("DELETE FROM inbox WHERE id=?", row["id"])
            count += 1
        return count

    def handle(self, entry):
        change = entry["changes"][0]
        field, value = change["field"], change["value"]
        if field == "account_update":
            return self.account_changed(entry, value)
        n = self.db.one("SELECT * FROM numbers WHERE id=? AND state<>'off'", value["metadata"]["phone_number_id"])
        if not n:
            return None
        app = self.shop(n["shop_id"])
        app.state.receive(wa.parse(dict(entry=[entry])))
        if field == "history":
            for part in value.get("history", []):
                self.history_arrived(n["id"], part)

    def history_arrived(self, id, part):
        if any(e.get("code") == DECLINED for e in part.get("errors", [])):
            self.db.update("numbers", id, history="declined")
        elif "metadata" in part or "threads" in part:
            progress = int(part.get("metadata", {}).get("progress") or 0)
            # Chunks come in any order, so the bar only moves forward and "done" stays done
            self.db.run(
                "UPDATE numbers SET progress=max(progress,?), history=CASE WHEN history='done' OR ?>=100 THEN 'done' ELSE 'coming' END WHERE id=?",
                progress, progress, id,
            )  # fmt: skip

    def account_changed(self, entry, value):
        if value.get("event") not in ("PARTNER_REMOVED", "ACCOUNT_OFFBOARDED"):
            return
        waba = value.get("waba_info", {}).get("waba_id") or entry.get("id")
        reason = value.get("disconnection_info", {}).get("reason")
        for n in self.db.all("SELECT * FROM numbers WHERE waba_id=? AND state<>'off'", waba):
            if (entry.get("time") or self.clock()) >= int(n["joined"]):  # a late notice about an earlier connection
                self.turned_off(n, WHY_OFF.get(reason, "It was disconnected in the WhatsApp Business app."))


class Line:
    """What one shop's screens may know about its number."""

    def __init__(self, numbers, shop_id, approved=False):
        self.numbers, self.shop_id, self.approved = numbers, shop_id, approved

    def status(self):
        n = self.numbers.of(self.shop_id)
        if not n:
            return dict(state="none")
        return {k: n[k] for k in ("state", "why", "display", "history", "progress", "joined")}

    def syncing(self):
        n = self.numbers.of(self.shop_id)
        return bool(n and n["state"] != "off" and self.numbers.clock() - n["joined"] < DAY)
