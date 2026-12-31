"""Many shops, each connected to its own number, against a stand-in for Meta's servers (fake_whatsapp.py)."""

import json
import os
import socket
import subprocess
import sys
import threading
import time

import httpx
import pytest
import uvicorn
from cryptography.fernet import Fernet

from app import numbers
from app.service import NEEDED, Gone, Service
from tests.fake_whatsapp import FakeWhatsApp
from tests.test_app import Reader

DAY = 86400
RIYA, DEV, MUM = "919811111111", "919822222222", "919833333333"


def msg(text, ago, me=False, **k):
    return dict(text=text, ago=ago, me=me, **k)


CHATS = [
    dict(phone=RIYA, messages=[msg("kitne ka hai", 2 * DAY), msg("1450 ka hai", 1.9 * DAY, True), msg("pack kar do", 3600)]),
    dict(phone=DEV, messages=[msg("paisa bhej diye 900", 20 * DAY), msg("bag toot gaya", 12 * DAY), msg("theek kar dete", 11 * DAY, True), msg("price?", 10 * DAY)]),
    dict(user_id="IN.77", username="silk.route", messages=[msg("price batao", 7200)]),
    dict(phone=MUM, messages=[msg("beta khana kha liya", 100 * DAY)]),
]  # fmt: skip


class World:
    def __init__(self, folder):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self.url = f"http://127.0.0.1:{port}"
        self.fake = FakeWhatsApp(self.url + "/webhook", retries=(0.01, 0.01)).__enter__()
        self.env = dict(
            DATA_DIR=str(folder), META_APP_ID="fake-app", META_APP_SECRET="fake-secret", META_CONFIG_ID="1", META_VERIFY_TOKEN="fake-verify",
            TOKEN_KEY=Fernet.generate_key().decode(), SIGNUP_CODE="open", GRAPH_URL=self.fake.url, META_SDK_URL=self.fake.url + "/sdk.js",
        )  # fmt: skip
        self.service = self.new_service()
        self.server = uvicorn.Server(uvicorn.Config(self.service, port=port, log_level="warning"))
        threading.Thread(target=self.server.run, daemon=True).start()
        while not self.server.started:
            time.sleep(0.02)

    def new_service(self):
        return Service(self.env, self.fake.now, Reader(), worker=False)

    def close(self):
        self.server.should_exit = True
        self.fake.__exit__()

    def shop(self, name="Asha", phone="9000000001", pin="123456"):
        c = httpx.Client(base_url=self.url, headers={"x-nocap": "1"}, trust_env=False)
        r = c.post("/api/setup", json=dict(code="open", name=name, phone=phone, pin=pin))
        assert r.status_code == 200, r.text
        return c

    def connect(self, c, **number):
        n = self.fake.do("number", **number)
        r = c.post("/api/connect", json=dict(code=n["code"], waba_id=n["waba_id"]))
        assert r.status_code == 200, r.text
        self.flow()
        return n

    def flow(self):
        """Let every webhook arrive and be worked through."""
        self.fake.settle()
        self.service.numbers.work()


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path)
    yield w
    w.close()


def people(c):
    return {x["name"] or x["phone"]: x for x in c.get("/api/contacts").json()}


def one(c, name):
    return c.get(f"/api/contacts/{people(c)[name]['id']}").json()


def line(c):
    return c.get("/api/me").json()["line"]


@pytest.mark.parametrize("trouble", [{}, dict(shuffle=True, repeat=2, chunk=1)])
def test_connecting_brings_in_people_and_past_chats(world, trouble):
    c = world.shop()
    assert line(c) == dict(state="none")
    world.connect(c, threads=CHATS, contacts=[dict(phone=RIYA, name="Riya Shah"), dict(phone="919899999999", name="Never Wrote")], **trouble)
    assert (line(c)["state"], line(c)["history"], line(c)["progress"]) == ("on", "done", 100)
    who = people(c)
    assert set(who) == {"Riya Shah", DEV, "silk.route", MUM}  # and nobody from the phone book who never wrote
    riya = one(c, "Riya Shah")
    assert riya["stage"] == "order" and riya["needs_reply"] and riya["messages"] == [] and riya["hidden"] == 3
    # Old payments and complaints that were answered are not today's work
    dev = who[DEV]
    assert not (dev["says_paid"] or dev["problem"] or dev["needs_reply"])
    assert {x["name"] for x in c.get("/api/today").json()} == {"Riya Shah", "silk.route"}
    assert c.get("/api/me").json()["business"] == "Asha Boutique"
    # The held names go once the day of syncing is over
    db = world.service.shop(c.cookies["nocap_shop"]).state.crm.db
    assert db.all("SELECT name FROM names")
    world.fake.do("clock", forward=DAY + 60)
    world.service.numbers.catch_up()
    assert db.all("SELECT * FROM names") == []


def test_replies_from_the_phone_arrive_by_themselves(world):
    c = world.shop()
    n = world.connect(c)
    id = n["phone_number_id"]
    world.fake.do("say", to=id, sender=RIYA, name="Riya", text="kitne ka hai", times=3)
    world.flow()
    riya = one(c, "Riya")
    assert len(riya["messages"]) == 1 and riya["needs_reply"] and riya["can_send"]
    # Opened from here, sent from the phone: known to be Asha's, and written once
    assert "wa.me" in c.post(f"/api/contacts/{riya['id']}/open", json=dict(text="1450 ka hai")).json()["url"]
    world.fake.do("echo", number=id, to=RIYA, text="1450 ka hai", times=2)
    world.fake.do("echo", number=id, to=RIYA, text="Aaj hi le lijiye")
    world.flow()
    riya = one(c, "Riya")
    assert [(m["body"], m["member_id"]) for m in riya["messages"][1:]] == [("1450 ka hai", 1), ("Aaj hi le lijiye", None)]
    assert not riya["needs_reply"]
    # Straight from here, within 24 hours
    assert c.post(f"/api/contacts/{riya['id']}/send", json=dict(text="Photo bhejun?")).status_code == 200
    assert world.fake.sent[-1]["to"] == RIYA
    world.flow()
    assert one(c, "Riya")["messages"][-1]["status"] == "delivered"
    # A name saved on the phone
    world.fake.do("contact", number=id, phone=RIYA, name="Riya Blue Kurti")
    world.flow()
    assert "Riya Blue Kurti" in people(c)


def test_shops_never_see_each_other(world):
    a, b = world.shop(), world.shop("Bilal", "9000000002", "222222")
    na, nb = world.connect(a, name="Asha Boutique"), world.connect(b, name="Bilal Books")
    for n, text in ((na, "kitne ka kurta"), (nb, "kitne ki kitaab")):
        world.fake.do("say", to=n["phone_number_id"], sender=RIYA, text=text)
    world.flow()
    assert one(a, "Riya")["ask"] == "kitne ka kurta" and one(b, "Riya")["ask"] == "kitne ki kitaab"
    # Asha's session with Bilal's shop in the cookie opens nothing
    mixed = dict(nocap=a.cookies["nocap"], nocap_shop=b.cookies["nocap_shop"])
    for path in ("contacts", "today", "khata", "export.csv", "connect", "contacts/1"):
        assert httpx.get(f"{world.url}/api/{path}", cookies=mixed, trust_env=False).status_code == 401
    for shop in ("../service", "0" * 16, "", "' OR 1=1"):
        assert httpx.get(f"{world.url}/api/contacts", cookies=dict(nocap=a.cookies["nocap"], nocap_shop=shop), trust_env=False).status_code == 401
    # One can't take the other's number, nor use a code for an account that isn't theirs
    code = world.fake.do("code", waba_id=nb["waba_id"])["code"]
    r = world.shop("Chor", "9000000003").post("/api/connect", json=dict(code=code))
    assert r.status_code == 400 and "another shop" in r.json()["detail"]
    code = world.fake.do("number")["code"]
    assert "didn't come from this sign-up" in a.post("/api/connect", json=dict(code=code, waba_id=nb["waba_id"])).json()["detail"]
    assert line(b)["state"] == "on"


def test_signing_in_finds_the_right_shop(world):
    a, b = world.shop(pin="111111"), world.shop("Bilal", "9000000002", "222222")
    b.post("/api/members", json=dict(name="Asha", phone="9000000001", pin="333333"))
    login = lambda pin: httpx.post(world.url + "/api/login", json=dict(phone="9000000001", pin=pin), headers={"x-nocap": "1"}, trust_env=False)
    assert login("111111").cookies["nocap_shop"] == a.cookies["nocap_shop"]
    assert login("333333").cookies["nocap_shop"] == b.cookies["nocap_shop"]
    assert login("000000").status_code == 401
    gone = next(m for m in b.get("/api/me").json()["members"] if m["name"] == "Asha")
    b.delete(f"/api/members/{gone['id']}")
    assert login("333333").status_code == 401
    r = httpx.post(world.url + "/api/setup", json=dict(code="no", name="X", phone="9000000009", pin="111111"), headers={"x-nocap": "1"}, trust_env=False)
    assert r.status_code == 403
    assert httpx.get(world.url + "/api/me", trust_env=False).json() == dict(signed_in=False, fresh=False, signup=True)


def test_history_declined(world):
    c = world.shop()
    n = world.connect(c, history="declined")
    assert (line(c)["state"], line(c)["history"]) == ("on", "declined")
    world.fake.do("say", to=n["phone_number_id"], text="price?")
    world.flow()
    assert people(c)["Riya"]["needs_reply"]


def test_a_missed_day_is_told_and_not_asked_for_late(world):
    c = world.shop()
    n = world.fake.do("number", threads=CHATS)
    real, down = world.service.graph.ask_for, []

    def unreachable(*a):
        down.append(a)
        raise numbers.GraphError("down", temporary=True)

    world.service.graph.ask_for = unreachable
    assert c.post("/api/connect", json=dict(code=n["code"])).json()["history"] == "waiting"
    world.fake.do("clock", forward=3600)
    world.service.numbers.catch_up()
    assert len(down) == 4
    world.service.graph.ask_for = real
    world.fake.do("clock", forward=DAY)
    world.service.numbers.catch_up()
    world.flow()
    assert line(c)["history"] == "missed" and people(c) == {}
    assert not any("smb_app_data" in r for r in world.fake.requests)


def test_a_restart_carries_on_asking(world):
    c = world.shop()
    n = world.fake.do("number", threads=CHATS)
    real = world.service.graph.ask_for
    world.service.graph.ask_for = lambda *a: (_ for _ in ()).throw(numbers.GraphError("down", temporary=True))
    c.post("/api/connect", json=dict(code=n["code"]))
    world.service.graph.ask_for = real
    world.service.numbers.catch_up()
    world.service.numbers.catch_up()  # and only once
    world.flow()
    assert line(c)["history"] == "done" and world.fake.numbers[n["phone_number_id"]]["synced"] == ["smb_app_state_sync", "history"]


def test_silence_after_yes_is_not_an_endless_bar(world):
    c = world.shop()
    world.connect(c, history="silent")
    assert line(c)["history"] == "waiting"
    world.fake.do("clock", forward=DAY + 60)
    world.service.numbers.catch_up()
    assert line(c)["history"] == "missed" and line(c)["state"] == "on"


def test_an_expired_token_asks_to_connect_again(world):
    c = world.shop()
    n = world.connect(c, threads=CHATS)
    world.fake.do("say", to=n["phone_number_id"], text="price?")
    world.flow()
    world.fake.do("expire", waba_id=n["waba_id"])
    r = c.post(f"/api/contacts/{people(c)['Riya']['id']}/send", json=dict(text="hi"))
    assert r.status_code == 502 and "Connect WhatsApp again" in r.json()["detail"]
    assert line(c)["state"] == "expired" and not one(c, "Riya")["can_send"]
    world.fake.do("say", to=n["phone_number_id"], text="koi hai? price?")  # chats still arrive
    world.flow()
    assert "koi hai" in one(c, "Riya")["ask"]
    code = world.fake.do("code", waba_id=n["waba_id"])["code"]
    before = len(world.fake.requests)
    assert c.post("/api/connect", json=dict(code=code)).json()["state"] == "on"
    assert not any("smb_app_data" in r for r in world.fake.requests[before:])  # nothing fetched twice
    assert one(c, "Riya")["can_send"]


def test_disconnecting_on_the_phone_and_coming_back(world):
    c = world.shop()
    n = world.connect(c, threads=CHATS)
    count = len(one(c, RIYA)["messages"]) + one(c, RIYA)["hidden"]
    world.fake.do("remove", number=n["phone_number_id"], reason="PRIMARY_INACTIVITY")
    world.flow()
    assert line(c)["state"] == "off" and "14 days" in line(c)["why"]
    assert world.service.db.one("SELECT token FROM numbers")["token"] is None
    assert not c.get("/api/me").json()["api"] and people(c)  # the list stays
    world.fake.do("clock", forward=60)
    code = world.fake.do("code", waba_id=n["waba_id"])["code"]
    assert c.post("/api/connect", json=dict(code=code)).status_code == 200
    world.fake.do("again", index=-1)  # the old goodbye, late: it is about the earlier connection
    world.flow()
    assert line(c)["state"] == "on" and line(c)["history"] == "done"
    assert len(one(c, RIYA)["messages"]) + one(c, RIYA)["hidden"] == count  # the same history again adds nothing


def test_what_cannot_be_connected(world):
    c = world.shop()
    n = world.fake.do("number", on_biz_app=False)
    say = lambda **k: c.post("/api/connect", json=k)
    assert "isn't used in the WhatsApp Business app" in say(code=n["code"]).json()["detail"]
    n = world.fake.do("number")
    world.fake.do("clock", forward=40)
    assert "expired" in say(code=n["code"]).json()["detail"]
    assert say(code="nonsense").status_code == 400
    world.connect(c)
    n = world.fake.do("number")
    assert "already connected to" in say(code=n["code"]).json()["detail"]
    assert c.delete("/api/connect").status_code == 200 and line(c)["state"] == "off"
    assert say(code=world.fake.do("code", waba_id=n["waba_id"])["code"]).status_code == 200


def test_webhooks_wait_encrypted_and_are_tried_again(world, capsys):
    c = world.shop()
    n = world.connect(c)
    assert httpx.post(world.url + "/webhook", content=b"{}", headers={"x-hub-signature-256": "sha256=0"}, trust_env=False).status_code == 403
    world.fake.do("say", to=n["phone_number_id"], text="secret price?")
    world.fake.settle()
    rows = world.service.db.all("SELECT body FROM inbox")
    assert len(rows) == 1 and b"secret" not in rows[0]["body"]
    app = world.service.shop(c.cookies["nocap_shop"])
    real = app.state.receive

    def broken(events):
        raise RuntimeError("secret price?")

    app.state.receive = broken
    assert world.service.numbers.work() == 0
    assert "secret" not in capsys.readouterr().out
    app.state.receive = real
    assert world.service.numbers.work() == 0  # not due yet
    world.fake.do("clock", forward=30)
    assert world.service.numbers.work() == 1 and people(c)["Riya"]["ask"] == "secret price?"
    assert world.service.db.all("SELECT * FROM inbox") == []


def test_not_a_customer_leaves_nothing_behind(world):
    c = world.shop()
    n = world.connect(c)
    say = lambda text: (world.fake.do("say", to=n["phone_number_id"], sender=MUM, name="Mum", text=text), world.flow())
    say("price of tomatoes?")
    id = people(c)["Mum"]["id"]
    event = c.patch(f"/api/contacts/{id}", json=dict(ignored=True)).json()["event"]
    say("khana kha liya?")
    mum = one(c, "Mum")
    assert c.get("/api/today").json() == [] and mum["messages"] == [] and mum["ask"] is None
    assert "tomatoes" not in c.get("/api/contacts").text
    assert c.get("/api/me").json()["people"] == 0
    c.post(f"/api/events/{event}/undo", json={})
    say("kitne ka hai")
    assert [x["name"] for x in c.get("/api/today").json()] == ["Mum"]
    assert [m["body"] for m in one(c, "Mum")["messages"]] == ["price of tomatoes?", "kitne ka hai"]  # a wrong tap loses nothing
    c.post(f"/api/contacts/{id}/note", json=dict(text="Asha's mother"))
    c.patch(f"/api/contacts/{id}", json=dict(ignored=True))
    world.fake.do("clock", forward=DAY + 60)
    world.service.tidy()
    db = world.service.shop(c.cookies["nocap_shop"]).state.crm.db
    assert [m["body"] for m in db.all("SELECT body FROM messages ORDER BY id")] == ["", "", "Asha's mother"]
    assert db.one("SELECT ask FROM contacts")["ask"] is None


def test_closing_a_shop_removes_everything(world):
    a, b = world.shop(), world.shop("Bilal", "9000000002", "222222")
    world.connect(a, threads=CHATS)
    shop = a.cookies["nocap_shop"]
    assert a.post("/api/close-shop", json=dict(pin="999999")).status_code == 403
    assert a.post("/api/close-shop", json=dict(pin="123456")).status_code == 200
    assert not list(world.service.folder.glob(f"shops/{shop}*"))
    assert [len(world.service.db.all(f"SELECT * FROM {t}")) for t in ("shops", "people", "numbers")] == [1, 1, 0]
    assert b.get("/api/contacts").status_code == 200


def test_it_carries_on_after_a_restart(world):
    c = world.shop()
    n = world.connect(c)
    world.fake.do("say", to=n["phone_number_id"], text="price?")
    world.fake.settle()
    fresh = world.new_service()
    assert fresh.numbers.work() == 1
    crm = fresh.shop(c.cookies["nocap_shop"]).state.crm
    assert crm.linked and crm.cloud.send("hello", RIYA)


def test_the_facebook_script_is_kept_to_one_page(world):
    c = world.shop()
    assert "facebook" in c.get("/connect").headers["content-security-policy"]
    for path in ("/", "/api/me", "/js/main.js", "/api/connect"):
        assert "facebook" not in c.get(path).headers["content-security-policy"]
    how = c.get("/api/connect").json()
    assert "fake-secret" not in str(how) and how["approved"] is False


def test_it_says_what_is_missing():
    with pytest.raises(SystemExit) as e:
        Service({})
    assert all(k in str(e.value) for k in NEEDED)


def refuse(*a, **k):
    raise numbers.GraphError("busy", temporary=True)


def test_a_wrong_key_stops_at_the_door_and_loses_nothing(world):
    c = world.shop()
    n = world.connect(c)
    world.fake.do("say", to=n["phone_number_id"], text="price?")
    world.fake.settle()
    right, world.env["TOKEN_KEY"] = world.env["TOKEN_KEY"], Fernet.generate_key().decode()
    with pytest.raises(SystemExit, match="TOKEN_KEY"):
        world.new_service()
    world.service.db.run("UPDATE numbers SET token=NULL, state='expired'")  # no token left to compare with
    with pytest.raises(SystemExit, match="TOKEN_KEY"):
        world.new_service()
    box, world.service.numbers.box = world.service.numbers.box, Fernet(world.env["TOKEN_KEY"])
    world.service.numbers.work()
    world.service.numbers.box, world.env["TOKEN_KEY"] = box, right
    world.fake.do("clock", forward=30)
    assert world.new_service().numbers.work() == 1 and people(c)["Riya"]["ask"] == "price?"


def test_a_webhook_that_keeps_failing_is_kept_counted_and_can_be_retried(world):
    c = world.shop()
    n = world.connect(c)
    world.fake.do("say", to=n["phone_number_id"], text="price?")
    world.fake.settle()
    app = world.service.shop(c.cookies["nocap_shop"])
    real, tried = app.state.receive, []
    app.state.receive = lambda events: tried.append(1) or 1 / 0
    for _ in range(12):
        world.service.numbers.work()
        world.fake.do("clock", forward=3700)
    health = lambda: {k: c.get("/health").json()[k] for k in ("waiting", "failed")}
    assert len(tried) == numbers.TRIES and health() == dict(waiting=0, failed=1)
    app.state.receive = real
    world.fake.do("say", to=n["phone_number_id"], sender=DEV, name="Dev", text="hello")  # others go on
    world.flow()
    assert set(people(c)) == {"Dev"}
    done = subprocess.run([sys.executable, "-m", "app.service", "retry"], env=dict(os.environ, DATA_DIR=world.env["DATA_DIR"]), capture_output=True, text=True)
    assert done.stdout.startswith("1 failed"), done.stderr
    world.service.numbers.work()
    assert health() == dict(waiting=0, failed=0) and people(c)["Riya"]["ask"] == "price?"


def test_a_failed_reconnect_leaves_the_number_as_it_was(world):
    c = world.shop()
    n = world.connect(c, threads=CHATS)
    before = line(c)
    world.fake.do("expire", waba_id=n["waba_id"])
    world.service.numbers.expired(n["phone_number_id"])
    real, world.service.graph.subscribe = world.service.graph.subscribe, refuse
    again = lambda: c.post("/api/connect", json=dict(code=world.fake.do("code", waba_id=n["waba_id"])["code"]))
    assert again().status_code == 400
    assert line(c) == dict(before, state="expired")
    world.fake.do("say", to=n["phone_number_id"], sender=RIYA, name="Riya", text="koi hai?")
    world.flow()
    assert "koi hai" in one(c, "Riya")["ask"]
    world.service.graph.subscribe = real
    assert again().status_code == 200 and line(c)["state"] == "on"
    # The same while it is still on: the old token goes on working
    world.service.graph.subscribe = refuse
    assert again().status_code == 400
    assert line(c)["state"] == "on" and line(c)["history"] == "done" and one(c, "Riya")["can_send"]
    # But a first try that fails connects nothing
    new = world.shop("Bilal", "9000000002")
    assert new.post("/api/connect", json=dict(code=world.fake.do("number")["code"])).status_code == 400
    assert line(new)["state"] == "off"


def test_two_shops_on_one_whatsapp_account(world):
    a, b = world.shop(), world.shop("Bilal", "9000000002")
    waba = "777000"
    na = world.fake.do("number", waba_id=waba)
    assert a.post("/api/connect", json=dict(code=na["code"])).status_code == 200
    nb = world.fake.do("number", waba_id=waba)
    assert b.post("/api/connect", json=dict(code=nb["code"], phone_number_id=nb["phone_number_id"])).status_code == 200
    world.flow()
    assert a.delete("/api/connect").status_code == 200
    for n in (na, nb):
        world.fake.do("say", to=n["phone_number_id"], text="price?")
    world.flow()
    assert people(a) == {} and people(b)["Riya"]["needs_reply"]
    assert b.delete("/api/connect").status_code == 200
    assert not world.fake.numbers[nb["phone_number_id"]]["subscribed"]


def test_the_same_phone_and_pin_in_two_shops(world):
    a, b = world.shop(), world.shop("Bilal", "9000000002", "222222")
    b.post("/api/settings", json=dict(business="Bilal Books"))
    b.post("/api/members", json=dict(name="Asha", phone="9000000001", pin="123456"))
    ids = [x.cookies["nocap_shop"] for x in (a, b)]

    def login(**k):
        return httpx.post(world.url + "/api/login", json=dict(dict(phone="9000000001", pin="123456"), **k), headers={"x-nocap": "1"}, trust_env=False)

    r = login()
    assert not r.cookies and sorted(x["name"] for x in r.json()["choose"]) == ["Asha's shop", "Bilal Books"]
    for id in ids:
        assert login(shop=id).cookies["nocap_shop"] == id
    assert login(shop=ids[1], pin="000000").status_code == 401  # and picking a shop is no way around the PIN


def test_guessing_the_pin_to_close_a_shop_is_stopped(world):
    c = world.shop()
    say = lambda pin: c.post("/api/close-shop", json=dict(pin=pin)).status_code
    assert [say("999999") for _ in range(6)] == [403] * 5 + [429]
    assert say("123456") == 429 and c.get("/api/contacts").status_code == 200
    world.fake.do("clock", forward=1000)
    assert say("123456") == 200


def test_one_broken_shop_does_not_stop_the_tidying_and_none_stays_open(world, capsys):
    shops = [world.shop(phone=f"900000000{i}") for i in range(3)]
    for c in shops:
        world.connect(c, threads=CHATS, contacts=[dict(phone="919899999999", name="Never Wrote")])
        c.post("/api/contacts", json=dict(name="Riya", phone=RIYA))
    first = world.service.db.one("SELECT id FROM shops")["id"]
    service = world.new_service()
    service.path(first).rename(service.path("kept"))
    service.path(first).write_bytes(b"not a database" * 100)
    for end in ("-wal", "-shm"):
        service.path(first).with_suffix(".db" + end).unlink(missing_ok=True)
    world.fake.do("clock", forward=8 * DAY)
    for db in [service.shop(c.cookies["nocap_shop"]).state.crm.db for c in shops if c.cookies["nocap_shop"] != first]:
        db.run("UPDATE messages SET body='old text'")
    service.open.clear()
    service.tidy()
    service.numbers.catch_up()
    assert first in capsys.readouterr().out and not service.open
    for c in shops:
        if c.cookies["nocap_shop"] != first:
            db = service.shop(c.cookies["nocap_shop"]).state.crm.db
            assert not db.all("SELECT 1 FROM messages WHERE body='old text'") and not db.all("SELECT * FROM names")
    service.open.clear()
    service.numbers.catch_up()
    assert [n["names_gone"] for n in service.db.all("SELECT * FROM numbers ORDER BY names_gone")] == [0, 1, 1]


def test_a_closed_shop_leaves_no_file_and_no_waiting_webhooks(world):
    c = world.shop()
    n = world.connect(c)
    world.fake.do("say", to=n["phone_number_id"], text="price?")
    world.fake.settle()
    shop = c.cookies["nocap_shop"]
    world.service.drop_shop(shop)
    with pytest.raises(Gone):
        world.service.shop(shop)
    assert not list(world.service.folder.glob("shops/*")) and world.service.db.all("SELECT * FROM inbox") == []
    assert c.get("/api/contacts").status_code == 401


def test_a_failed_webhook_goes_when_message_text_goes(world, capsys):
    c = world.shop()
    n = world.connect(c)
    world.fake.do("say", to=n["phone_number_id"], text="price?")
    world.fake.settle()
    world.service.db.run("UPDATE inbox SET tries=?", numbers.TRIES)
    world.fake.do("clock", forward=6 * DAY)
    world.service.tidy()
    assert c.get("/health").json()["failed"] == 1
    world.fake.do("clock", forward=DAY + 60)
    world.service.tidy()
    assert world.service.db.all("SELECT * FROM inbox") == [] and "Deleted 1 failed" in capsys.readouterr().out


def test_a_service_file_from_the_first_version_still_works(world):
    c = world.shop()
    n = world.connect(c)
    for table, column in numbers.ADDED:
        world.service.db.run(f"ALTER TABLE {table} DROP COLUMN {column.split()[0]}")
    fresh = world.new_service()
    fresh.numbers.catch_up()
    body = dict(entry=[dict(id=n["waba_id"], changes=[dict(field="messages", value=dict(metadata=dict(phone_number_id=n["phone_number_id"])))])])
    fresh.numbers.receive(json.dumps(body))
    assert fresh.numbers.counts() == dict(waiting=1, failed=0)
    assert fresh.db.one("SELECT subscribed_at FROM numbers")["subscribed_at"]


def test_a_crash_before_subscribing_is_made_good(world):
    c = world.shop()
    n = world.fake.do("number", threads=CHATS)
    real = world.service.graph.subscribe

    def crash(*a):
        raise KeyboardInterrupt

    world.service.graph.subscribe = crash
    with pytest.raises(KeyboardInterrupt):
        world.service.numbers.connect(c.cookies["nocap_shop"], n["code"])
    world.service.graph.subscribe = refuse
    world.service.numbers.catch_up()  # still busy: nothing is asked for before we can receive it
    assert line(c)["state"] == "on" and not world.fake.numbers[n["phone_number_id"]]["synced"]
    world.service.graph.subscribe = real
    world.service.numbers.catch_up()
    world.flow()
    assert line(c)["history"] == "done" and RIYA in people(c)
