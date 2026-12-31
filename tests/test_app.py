import hashlib, hmac, io, json, zipfile
from datetime import datetime
import pytest
from fastapi.testclient import TestClient
from app import extract, whatsapp as wa
from app.main import create
from app.rules import settle

NOW = datetime(2027, 1, 6, 11, 0, tzinfo=extract.IST)  # a Wednesday
T = NOW.timestamp()


class Reader:
    """Stands in for the model so that these tests check the CRM, not the AI."""

    threshold, name = 0.8, "fake"

    def read(self, texts):
        rules = [
            ("bhej diye", "payment"),
            ("paid", "payment"),
            ("toot", "problem"),
            ("nahi chahiye", "not_interested"),
            ("baad", "later"),
            ("batati", "later"),
            ("pack", "order"),
            ("kitne", "price"),
            ("price", "price"),
            ("ok", "chat"),
            ("thanks", "chat"),
            ("hi", "chat"),
        ]
        return [next(((l, 0.95) for k, l in rules if k in t.lower()), ("enquiry", 0.4)) for t in texts]


class Cloud:
    def __init__(self):
        self.sent, self.fail = [], False

    def send(self, text, phone=None, user_id=None):
        if self.fail:
            raise wa.SendError("nope")
        self.sent.append((text, phone, user_id))
        return f"wamid.out{len(self.sent)}"


class Box:
    def __init__(self, tmp, api=True):
        self.t = T
        self.cloud = Cloud()
        self.app = create(
            dict(
                DB_PATH=str(tmp / "t.db"), SETUP_CODE="abc", WA_APP_SECRET="s3", WA_VERIFY_TOKEN="v", WA_PHONE_ID="P1"
            ),
            lambda: self.t,
            self.cloud if api else None,
            Reader(),
        )
        self.c = TestClient(self.app, headers={"x-nocap": "1"})
        self.crm = self.app.state.crm
        self.n = 0
        assert (
            self.c.post("/api/setup", json=dict(code="abc", name="Asha", phone="9000000001", pin="123456")).status_code
            == 200
        )

    def hook(self, field, value, secret="s3", own="P1"):
        raw = json.dumps(
            dict(entry=[dict(changes=[dict(field=field, value=dict(value, metadata=dict(phone_number_id=own)))])])
        ).encode()
        return self.c.post(
            "/webhook",
            content=raw,
            headers={"x-hub-signature-256": "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()},
        )

    def says(self, body, phone="919811111111", uid=None, name="Riya", id=None, ts=None, own="P1"):
        self.n += 1
        m = dict(id=id or f"in{self.n}", timestamp=str(int(ts or self.t)), type="text", text=dict(body=body))
        c = dict(profile=dict(name=name))
        if phone:
            m["from"] = c["wa_id"] = phone
        if uid:
            m["from_user_id"] = c["user_id"] = uid
        return self.hook("messages", dict(contacts=[c], messages=[m]), own=own)

    def one(self, q="Riya"):
        return self.c.get("/api/contacts/%d" % self.c.get("/api/contacts", params=dict(q=q)).json()[0]["id"]).json()


@pytest.fixture
def box(tmp_path):
    return Box(tmp_path)


@pytest.mark.parametrize(
    "text,bare,want",
    [
        ("₹1,500 done", 0, 1500),
        ("1.5k", 0, 1500),
        ("2 lakh", 0, 200000),
        ("rs 450/-", 0, 450),
        ("800 rupees", 0, 800),
        ("1,25,000 rs", 0, 125000),
        ("2500 on gpay", 0, None),
        ("Sent 2500 on gpay", 1, 2500),
        ("UTR 430918273645", 1, None),
        ("4pm", 1, None),
        ("12/01/2027 ko 700 bheja", 1, 700),
        ("flat 302, 411038", 0, None),
        ("2 kg", 1, None),
        ("500 aur 700", 1, None),
        ("15 sau rupaye", 0, 1500),
        ("dhai hazaar", 0, 2500),
        ("payment 1450 kar diya order 88213", 1, 1450),
        ("2 lakh 50 hazaar", 0, 250000),
        ("dedh lakh", 0, 150000),
        ("saade teen hazaar", 0, 3500),
        ("2 hazaar 500 bhej diye", 1, 2500),
        ("do sau gram paneer", 0, None),
        ("do sau bheje", 1, 200),
        ("ढाई हजार", 0, 2500),
        ("Rs. 1,250.50", 0, 1250),
        ("₹2k", 0, 2000),
        ("paanch log aayenge", 0, None),
        ("order no. 4521 ka 900 diya", 1, 900),
        ("Rs 500 x 3 = 1500 paid", 1, None),
        ("₹500 off ke baad 2000 bheja", 1, None),
        ("₹500 ya ₹700", 0, None),
        ("do sau gram chahiye", 1, None),
        ("500 gram ka 900 diya", 1, 900),
        ("do hazaar piece", 0, None),
        ("₹500 bheja, 500 mila?", 1, 500),
        ("5 crore", 0, 50000000),
    ],
)
def test_amount(text, bare, want):
    assert extract.amount(text, bool(bare)) == want


@pytest.mark.parametrize(
    "text,want",
    [
        ("kal", "2027-01-07 10:00"),
        ("parso shaam ko", "2027-01-08 17:00"),
        ("friday 4pm", "2027-01-08 16:00"),
        ("wednesday", "2027-01-13 10:00"),
        ("5 tarikh", "2027-02-05 10:00"),
        ("10 tarikh ke baad", "2027-01-10 10:00"),
        ("next week", "2027-01-13 10:00"),
        ("2 mahine baad", "2027-03-07 10:00"),
        ("do din baad", "2027-01-08 10:00"),
        ("diwali ke baad", "2027-10-30 10:00"),
        ("Remind me after Holi please", "2027-03-24 10:00"),
        ("sham 6 baje", "2027-01-06 18:00"),
        ("kal 11 baje", "2027-01-07 11:00"),
        ("5 Jan", "2028-01-05 10:00"),
        ("20 feb", "2027-02-20 10:00"),
        ("कल शाम", "2027-01-07 17:00"),
        ("soch ke batata hu", None),
        ("mujhe do saree", None),
        ("31 feb", None),
        ("class 9th", None),
        ("9am", "2027-01-07 09:00"),
        ("shaadi 15 feb ko hai, usse pehle dekhte hai", "2027-02-12 10:00"),
        ("holi se pehle", "2027-03-20 10:00"),
        ("before friday", None),
        ("pehle husband se puchungi, friday ko batati hu", "2027-01-08 10:00"),
        ("salary aane ke baad", "2027-02-01 10:00"),
        ("month end pe", "2027-01-31 10:00"),
        ("baad me batata hu, main 2 market jaake dekhta hu", None),
        ("10 decoration piece", None),
        ("2 din pehle bola tha", None),
        ("2 days ago", None),
        ("5 march ko", "2027-03-05 10:00"),
        ("12 sept", "2027-09-12 10:00"),
        ("kal dhai baje", "2027-01-07 14:30"),
        ("kal saade teen baje", "2027-01-07 15:30"),
        ("friday do baje", "2027-01-08 14:00"),
    ],
)
def test_when(text, want):
    d = extract.when(text, NOW)
    assert (d and d.strftime("%Y-%m-%d %H:%M")) == want


def test_a_sale_from_hello_to_paid(box):
    box.says("Hi")
    r = box.one()
    assert r["stage"] == "new" and r["needs_reply"]
    box.says("kitne ka hai")
    box.says("theek hai pack kar do")
    assert box.one()["stage"] == "order"
    box.says("Sent 1500, paise bhej diye")
    r = box.one()
    assert r["says_paid"] and r["claimed"] == 1500 and r["amount"] is None and r["stage"] == "order"  # a claim is not money
    t = box.c.get("/api/today").json()
    assert len(t) == 1 and t[0]["reason"] == "paid"
    box.c.patch(f"/api/contacts/{r['id']}", json=dict(stage="paid"))
    r = box.one()
    assert r["stage"] == "paid" and not r["says_paid"]
    box.t += 86400
    box.says("ek aur pack kar do")
    r = box.one()
    assert r["stage"] == "order" and r["amount"] is None


def test_low_confidence_moves_nothing(box):
    box.says("some odd words")
    r = box.one()
    assert r["stage"] == "new" and r["messages"][0]["label"] is None and not r["events"]


def test_later_sets_reminder_and_reply_clears_it_when_due(box):
    box.says("friday ko batati hu")
    r = box.one()
    assert datetime.fromtimestamp(r["remind_at"], extract.IST).strftime("%a %H") == "Fri 10"
    box.c.post(f"/api/contacts/{r['id']}/send", json=dict(text="sure"))
    assert box.one()["remind_at"]
    assert box.c.get("/api/today").json() == []
    box.t += 2 * 86400
    assert box.c.get("/api/today").json()[0]["reason"] == "due"
    box.c.post(f"/api/contacts/{r['id']}/replied", json=dict(text="hello?"))
    assert box.one()["remind_at"] is None


def test_undo_and_correction(box):
    box.says("nahi chahiye")
    r = box.one()
    assert r["stage"] == "lost"
    assert box.c.post(f"/api/events/{r['events'][0]['id']}/undo", json={}).status_code == 200
    assert box.one()["stage"] == "new"
    assert box.c.post(f"/api/events/{r['events'][0]['id']}/undo", json={}).status_code == 404
    box.says("bag toot gaya")
    r = box.one()
    assert r["problem"]
    m = r["messages"][-1]["id"]
    box.c.post(f"/api/messages/{m}/label", json=dict(label="order"))
    r = box.one()
    assert not r["problem"] and r["stage"] == "order"
    assert "order\tbag toot gaya" in box.c.get("/api/corrections.tsv").text


def test_undo_keeps_later_human_changes(box):
    box.says("pack kar do")
    r = box.one()
    box.c.patch(f"/api/contacts/{r['id']}", json=dict(stage="paid"))
    box.c.post(f"/api/events/{r['events'][0]['id']}/undo", json={})
    assert box.one()["stage"] == "paid"


def test_thanks_does_not_need_a_reply_but_a_new_hi_does(box):
    box.says("kitne ka")
    id = box.one()["id"]
    box.c.post(f"/api/contacts/{id}/send", json=dict(text="500"))
    box.t += 60
    box.says("ok thanks")
    r = box.one()
    assert not r["needs_reply"] and r["ask"] == "kitne ka"
    box.says("Hi", phone="919822222222", name="Neel")
    assert box.one("Neel")["needs_reply"]


def test_no_thanks_goes_last_then_away(box):
    box.says("nahi chahiye")
    box.says("kitne ka", phone="919822222222", name="Neel")
    assert [x["reason"] for x in box.c.get("/api/today").json()] == ["reply", "no"]
    box.t += 3 * 86400
    assert [x["reason"] for x in box.c.get("/api/today").json()] == ["reply"]


def test_quiet_people_come_back(box):
    box.says("kitne ka")
    id = box.one()["id"]
    box.c.post(f"/api/contacts/{id}/send", json=dict(text="500"))
    assert not box.c.get("/api/today").json()
    box.t += 4 * 86400
    x = box.c.get("/api/today").json()
    assert x[0]["reason"] == "quiet" and "4 days" in x[0]["why"]


def test_webhook_security_and_repeats(box):
    assert box.hook("messages", {}, secret="wrong").status_code == 403
    assert box.c.post("/webhook", content=b"{}").status_code == 403
    box.says("kitne", id="same")
    box.says("kitne", id="same")
    assert len(box.one()["messages"]) == 1
    box.says("kitne", phone="919833333333", name="Else", own="OTHER")
    assert not box.c.get("/api/contacts?q=Else").json()
    assert (
        box.c.get("/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "v", "hub.challenge": "42"}).text
        == "42"
    )
    assert (
        box.c.get(
            "/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "x", "hub.challenge": "42"}
        ).status_code
        == 403
    )


def test_username_customer_without_a_phone_number(box):
    box.says("kitne ka hai", phone=None, uid="IN.123", name="Zoya")
    r = box.one("Zoya")
    assert r["phone"] is None and r["can_send"]
    box.c.post(f"/api/contacts/{r['id']}/send", json=dict(text="500"))
    assert box.cloud.sent[-1] == ("500", None, "IN.123")
    box.says("pack kar do", phone="919844444444", name="Zoya")
    assert len(box.c.get("/api/contacts?q=Zoya").json()) == 2
    box.says("ok", phone="919844444444", uid="IN.123", name="Zoya")
    x = box.c.get("/api/contacts?q=Zoya").json()
    assert len(x) == 1 and x[0]["phone"] == "919844444444" and x[0]["user_id"] == "IN.123" and x[0]["stage"] == "order"


def test_replies_from_the_business_app_and_history(box):
    box.says("kitne ka")
    box.hook(
        "smb_message_echoes",
        dict(
            contacts=[dict(wa_id="919811111111")],
            message_echoes=[
                {
                    "from": "91900",
                    "to": "919811111111",
                    "id": "e1",
                    "timestamp": str(int(box.t) + 5),
                    "type": "text",
                    "text": {"body": "500 ka"},
                }
            ],
        ),
    )
    r = box.one()
    assert not r["needs_reply"] and r["stage"] == "talking" and r["messages"][-1]["direction"] == "out"
    th = dict(
        id="919855555555",
        context=dict(wa_id="919855555555", user_id="IN.9", username="om"),
        messages=[
            {
                "from": "919855555555",
                "from_user_id": "IN.9",
                "id": "h1",
                "timestamp": str(int(T - 90 * 86400)),
                "type": "text",
                "text": {"body": "nahi chahiye"},
            },
            {
                "from": "91900",
                "id": "h2",
                "timestamp": str(int(T - 90 * 86400 + 60)),
                "type": "text",
                "text": {"body": "fine"},
            },
        ],
    )
    assert box.hook("history", dict(history=[dict(threads=[th])])).status_code == 200
    r = box.one("om")
    assert r["stage"] == "talking" and r["messages"] == [] and r["hidden"] == 2
    box.hook(
        "smb_app_state_sync",
        dict(
            state_sync=[
                dict(type="contact", action="add", contact=dict(full_name="Om Shah", phone_number="919855555555")),
                dict(type="contact", action="add", contact=dict(full_name="Doctor", phone_number="919866666666")),
            ]
        ),
    )
    assert box.one("Om Shah") and not box.c.get("/api/contacts?q=Doctor").json()


def test_sending_rules(box):
    box.says("kitne")
    id = box.one()["id"]
    box.cloud.fail = True
    assert (
        box.c.post(f"/api/contacts/{id}/send", json=dict(text="x")).status_code == 502
        and len(box.one()["messages"]) == 1
    )
    box.cloud.fail = False
    box.t += 90000
    assert box.c.post(f"/api/contacts/{id}/send", json=dict(text="x")).status_code == 409 and not box.cloud.sent
    assert (
        box.c.post(f"/api/contacts/{id}/open", json=dict(text="a & b")).json()["url"]
        == "https://wa.me/919811111111?text=a%20%26%20b"
    )


def test_team_commands(box):
    box.says("kitne ka")
    say = lambda t: (box.says(t, phone="919000000001", name="Asha"), box.cloud.sent[-1][0])[1]
    assert "Riya: Waiting for your reply" in say("due")
    assert "Noted" in say("note riya: wants blue")
    assert box.one()["messages"][-1]["body"] == "wants blue"
    assert "Fri" in say("remind riya friday 4pm") and box.one()["remind_at"]
    assert (
        "₹1,500" in say("paid riya 1500") and box.crm.khata.due(box.one()["id"]) == 0 and box.one()["stage"] == "paid"
    )
    assert "can't find" in say("find nobody") and "due" in say("blah")
    assert not box.c.get("/api/contacts?q=Asha").json()
    box.says("kitne", phone="919877777777", name="Riya S")
    assert "Which one" in say("find ri")


AND = "05/01/27, 8:05 pm - Messages and calls are end-to-end encrypted. Tap to learn more.\n05/01/27, 8:05 pm - Meena: Namaste\n05/01/27, 8:06\u202fpm - Meena: kitne ka hai\nred wala: large\n05/01/27, 8:07 pm - Asha Boutique: 1500\n05/01/27, 8:09 pm - Meena: <Media omitted>\n06/01/27, 9:00 am - Meena: friday ko batati hu\n"
IOS = "\ufeff[05/01/27, 8:05:12\u202fPM] Meena: \u200eMessages and calls are end-to-end encrypted.\r\n[05/01/27, 8:06:00\u202fPM] Meena: kitne: ka hai\r\n\u200e[13/01/27, 20:07:01] Shop: hello\r\n"


def test_reading_exports():
    x = wa.read_export(AND.encode(), "WhatsApp Chat with Meena.txt")
    assert x["title"] == "Meena" and x["senders"] == ["Meena", "Asha Boutique"] and len(x["messages"]) == 5
    assert x["messages"][1][2] == "kitne ka hai\nred wala: large"
    assert datetime.fromtimestamp(x["messages"][0][0], extract.IST).strftime("%d %b %H:%M") == "05 Jan 20:05"
    b = io.BytesIO()
    z = zipfile.ZipFile(b, "w")
    z.writestr("_chat.txt", IOS)
    z.close()
    y = wa.read_export(b.getvalue(), "WhatsApp Chat - Meena.zip")
    assert y["title"] == "Meena" and [m[2] for m in y["messages"]] == ["kitne: ka hai", "hello"]
    us = wa.read_export(b"1/13/27, 8:05 PM - A: x\n1/14/27, 8:05 PM - B: y\n", "")
    assert datetime.fromtimestamp(us["messages"][0][0], extract.IST).month == 1
    for bad in (b"hello", b"", b"PK\x03\x04junk"):
        with pytest.raises(wa.ExportError):
            wa.read_export(bad, "x")


def test_import_keeps_facts_not_chat(box):
    up = lambda txt: box.c.post(
        "/api/import", files=dict(file=("WhatsApp Chat with Meena.txt", txt.encode(), "text/plain"))
    )
    x = up(AND).json()
    assert x["me"] == "Asha Boutique"
    r = box.c.post(f"/api/import/{x['token']}", data=dict(me=x["me"], phone="98111 22222")).json()
    c = box.one("Meena")
    assert (
        r["added"] == 5
        and c["phone"] == "919811122222"
        and c["remind_at"]
        and c["ask"] == "friday ko batati hu"
        and c["messages"] == []
        and c["hidden"] == 5
    )
    x = up(AND + "06/01/27, 9:30 am - Meena: pack kar do\n").json()
    assert box.c.post(f"/api/import/{x['token']}", data=dict(me=x["me"])).json()["added"] == 1
    assert box.one("Meena")["stage"] == "order" and len(box.c.get("/api/contacts").json()) == 1
    g = up("05/01/27, 8:05 pm - A: x\n05/01/27, 8:05 pm - B: x\n05/01/27, 8:05 pm - C: x\n")
    assert g.status_code == 400 and "group" in g.json()["detail"]


def test_no_duplicates_after_the_text_is_wiped(box):
    ts = T - 3600
    m = datetime.fromtimestamp(ts, extract.IST).strftime("%d/%m/%y, %I:%M %p")
    box.says("Blue suit chahiye", name="Meena", ts=ts + 20)
    id = box.one("Meena")["id"]
    box.c.post(f"/api/contacts/{id}/replied", json=dict(text="Haan ji"))
    box.t += 8 * 86400
    box.crm.tidy()
    old = datetime.fromtimestamp(T - 60, extract.IST).strftime("%d/%m/%y, %I:%M %p")
    chat = wa.read_export(
        f"{m} - Meena: Blue suit chahiye\n{old} - Me: Haan ji\n{old} - Me: Haan ji\n".encode(), "Meena.txt"
    )
    assert box.crm.import_chat(chat, "Me", "919811111111") == (
        id,
        1,
    )  # only the second, really repeated "Haan ji" is new
    assert box.crm.import_chat(chat, "Me") == (id, 0)


def test_text_expires_unless_kept(box):
    box.says("kitne ka")
    id = box.one()["id"]
    box.c.post(f"/api/contacts/{id}/note", json=dict(text="likes blue"))
    box.t += 8 * 86400
    box.crm.tidy()
    r = box.c.get(f"/api/contacts/{id}").json()
    assert [m["body"] for m in r["messages"]] == ["likes blue"] and r["hidden"] == 1 and r["ask"] == "kitne ka"


def test_delete_really_deletes(box, tmp_path):
    box.says("kitne ka zzsecretzz")
    id = box.one()["id"]
    assert box.c.request("DELETE", f"/api/contacts/{id}").status_code == 200
    assert box.c.get(f"/api/contacts/{id}").status_code == 404
    assert not any(b"zzsecretzz" in f.read_bytes() for f in tmp_path.iterdir())


def test_reimport_keeps_what_people_did(box):
    def imp(txt):
        x = box.c.post(
            "/api/import", files=dict(file=("WhatsApp Chat with Meena.txt", txt.encode(), "text/plain"))
        ).json()
        return box.c.post(f"/api/import/{x['token']}", data=dict(me="Asha Boutique")).json()

    imp(AND)
    id = box.one("Meena")["id"]
    box.c.patch(f"/api/contacts/{id}", json=dict(name="Meena Aunty", amount=1400, remind_at=None, stage="paid"))
    box.c.patch(f"/api/contacts/{id}", json=dict(name="Meena"))
    assert imp(AND)["added"] == 0
    r = box.one("Meena")
    assert (r["stage"], r["amount"], r["remind_at"]) == ("paid", 1400, None)


def test_dates_count_from_the_message_and_settle(box):
    old = "03/01/27, 9:00 am - Meena: kal batati hu\n"
    imp = lambda t: box.crm.import_chat(wa.read_export(t.encode(), "Meena.txt"), "Me")[0]
    c = box.crm.contact(imp(old))
    assert datetime.fromtimestamp(c["remind_at"], extract.IST).day == 4 and box.crm.today()[0]["reason"] == "reply"
    c = box.crm.contact(imp(old + "03/01/27, 9:05 am - Me: ok ji\n"))
    assert box.crm.today()[0]["reason"] == "due"
    c = box.crm.contact(imp(old + "03/01/27, 9:05 am - Me: ok ji\n05/01/27, 9:05 am - Meena: pack kar do\n"))
    assert c["remind_at"] is None and c["stage"] == "order"


def test_unclear_dates_are_asked_not_guessed(box):
    box.says("soch ke baad me batati hu")
    r = box.one()
    assert r["remind_at"] is None and r["needs_date"]
    box.c.post(f"/api/contacts/{r['id']}/send", json=dict(text="ok"))
    assert box.c.get("/api/today").json()[0]["reason"] == "date"
    assert box.c.patch(f"/api/contacts/{r['id']}", json=dict(remind_text="soon")).status_code == 400
    box.c.patch(f"/api/contacts/{r['id']}", json=dict(remind_text="friday"))
    assert not box.c.get("/api/today").json()


def test_three_people_at_once(box):
    box.c.post("/api/members", json=dict(name="Bo", phone="9000000002", pin="222222"))
    bo = TestClient(box.app, headers={"x-nocap": "1"})
    bo.post("/api/login", json=dict(phone="9000000002", pin="222222"))
    box.says("kitne ka")
    r = box.one()
    id, seen = r["id"], r["messages"][-1]["id"]
    assert bo.post(f"/api/contacts/{id}/send", json=dict(text="500", seen=seen)).status_code == 200
    assert box.one()["owner_id"] == 2
    x = box.c.post(f"/api/contacts/{id}/send", json=dict(text="600", seen=seen))
    assert x.status_code == 409 and "Bo already replied" in x.json()["detail"]
    assert bo.patch(f"/api/contacts/{id}", json=dict(amount=500, was=dict(amount=None))).status_code == 200
    x = box.c.patch(f"/api/contacts/{id}", json=dict(amount=600, was=dict(amount=None)))
    assert x.status_code == 409 and "Bo changed" in x.json()["detail"] and box.one()["amount"] == 500
    assert not box.c.get("/api/today").json() and len(bo.get("/api/today?mine=true").json()) == 0


def test_khata_part_payments_and_undo(box):
    box.says("pack kar do")
    id = box.one()["id"]
    pay = lambda kind, n: box.c.post(f"/api/contacts/{id}/money", json=dict(kind=kind, amount=n)).json()
    box.c.patch(f"/api/contacts/{id}", json=dict(amount=2000))
    r = pay("received", 500)
    c = box.one()
    assert (r["due"], c["stage"], c["amount"], len(c["entries"])) == (1500, "order", None, 2)
    assert box.c.get("/api/khata").json()["owed"] == 1500 and box.c.get("/api/khata").json()["week"] == 500
    box.c.post(f"/api/events/{r['event']}/undo", json={})
    c = box.one()
    assert (c["due"], c["amount"], c["entries"]) == (0, 2000, [])
    pay("received", 500)
    assert pay("received", 1500)["due"] == 0 and box.one()["stage"] == "paid"
    assert pay("received", 300)["due"] == 0  # nothing owed: a sale and its payment together
    assert pay("gave", 700)["due"] == 700 and pay("received", 1000)["due"] == -300 and box.one()["stage"] == "paid"
    assert box.c.post(f"/api/contacts/{id}/money", json=dict(kind="received", amount=0)).status_code == 422


def test_the_same_money_is_not_written_twice_by_accident(box):
    box.says("pack kar do")
    id = box.one()["id"]
    pay = lambda **k: box.c.post(f"/api/contacts/{id}/money", json=dict(dict(kind="received", amount=1450), **k))
    first = pay().json()
    r = pay()
    assert r.status_code == 409 and "You already wrote ₹1,450" in r.json()["detail"]
    assert box.c.get("/api/khata").json()["month"] == 1450
    assert "already written" in box.crm.command("paid riya 1450", 1)
    assert "written down" in box.crm.command("paid riya 1450 again", 1)
    assert pay(again=True).status_code == 200 and pay(amount=1451).status_code == 200
    box.t += 2 * 86400
    assert pay().status_code == 200
    # An undone payment doesn't count
    e = pay(amount=77).json()["event"]
    box.c.post(f"/api/events/{e}/undo", json={})
    assert pay(amount=77).status_code == 200 and first["due"] == 0


def test_money_settles_the_old_bill_first(box):
    pay = lambda **k: box.c.post(f"/api/contacts/{id}/money", json=dict(kind="received", **k)).json()
    box.says("price kya hai")
    id = box.one()["id"]
    box.crm.khata.gave(id, 2000, 1)
    box.crm.db.update("contacts", id, stage="talking")  # they are asking about something new
    box.says("purana 2000 bhej diye")
    c = box.one()
    assert (c["claimed"], c["amount"], c["stage"]) == (2000, None, "talking")
    assert [x["id"] for x in box.c.get("/api/khata").json()["claims"]] == [id]
    assert pay(amount=2000)["due"] == 0
    c = box.one()
    assert (c["claimed"], c["says_paid"], c["stage"]) == (None, 0, "talking")
    # An order being discussed stays open while an older bill is paid
    box.crm.khata.gave(id, 300, 1)
    box.c.patch(f"/api/contacts/{id}", json=dict(amount=900, stage="order"))
    assert pay(amount=300)["due"] == 0 and (box.one()["amount"], box.one()["stage"]) == (900, "order")
    assert pay(amount=900)["due"] == 0 and (box.one()["amount"], box.one()["stage"]) == (None, "paid")


def test_advances_and_part_payments_are_kept(box):
    pay = lambda **k: box.c.post(f"/api/contacts/{id}/money", json=dict(kind="received", **k)).json()
    box.says("suit silwana hai")
    id = box.one()["id"]
    r = pay(amount=500, advance=True)
    assert r["due"] == -500 and box.one()["stage"] == "order"
    box.crm.khata.gave(id, 400, 1)
    assert box.one()["due"] == -100 and box.one()["stage"] == "paid"
    box.crm.khata.gave(id, 2000, 1)
    assert box.one()["due"] == 1900 and box.one()["stage"] == "order"
    assert pay(amount=1900)["due"] == 0
    assert pay(amount=500, total=1450, again=True)["due"] == 950
    assert pay(amount=950)["due"] == 0


def test_dues_are_dated_from_the_oldest_unpaid_sale(box):
    id = box.crm.person("919800000001", None, "Owes")["id"]
    k, day = box.crm.khata, 86400
    k.gave(id, 1000, 1)
    box.t = T + 20 * day
    k.gave(id, 200, 1)
    box.t = T + 21 * day
    assert k.dues()[id] == dict(due=1200, since=T) and "since 6 Jan" in k.nudges(box.t)[id][1]
    k.received(id, 1000, 1)
    assert k.dues()[id] == dict(due=200, since=T + 20 * day) and id not in k.nudges(box.t)


def test_an_order_keeps_a_price_written_in_rupees(box):
    box.says("2 kurti pack kar do, ₹1450")
    assert box.one()["amount"] == 1450


def test_money_owed_and_regulars_come_up(box):
    a, b = (box.crm.person(p, None, n)["id"] for p, n in (("919800000001", "Owes"), ("919800000002", "Regular")))
    box.c.post("/api/settings", json=dict(upi="asha@okaxis"))
    box.crm.khata.gave(a, 900, 1)
    [(setattr(box, "t", T + k * 30 * 86400), box.crm.khata.received(b, 400, 1)) for k in range(3)]
    box.t = T + 8 * 86400
    assert [x["reason"] for x in box.crm.today()] == ["owes"]
    assert "₹900" in box.crm.today()[0]["draft"] and "asha@okaxis" in box.crm.today()[0]["draft"]
    box.t = T + 91 * 86400
    x = {c["name"]: c for c in box.crm.today()}
    assert x["Regular"]["reason"] == "again" and "30 days" in x["Regular"]["why"]
    box.says("stop messaging me", phone="919800000001")
    assert box.crm.contact(a)["stop"] == 1


def test_saved_replies_fill_themselves(box):
    box.says("kitne")
    id = box.one()["id"]
    r = {x["title"]: x["body"] for x in box.one()["replies"]}
    assert "Hi Riya, [amount] is due" in r["How to pay"] and "[UPI ID]" in r["How to pay"]
    box.c.patch(f"/api/contacts/{id}", json=dict(amount=1450))
    box.c.post("/api/settings", json=dict(upi="asha@ybl", business="Asha"))
    assert "₹1,450 is due. Please pay by UPI to asha@ybl" in next(
        x["body"] for x in box.one()["replies"] if x["title"] == "How to pay"
    )
    assert box.c.post("/api/settings", json=dict(upi="not an id")).status_code == 422
    n = box.c.post("/api/replies", json=dict(title="Hours", body="10 to 8")).json()["id"]
    box.c.patch(f"/api/replies/{n}", json=dict(title="Hours", body="11 to 8"))
    assert "11 to 8" in str(box.c.get("/api/replies").json())
    box.c.request("DELETE", f"/api/replies/{n}")
    assert len(box.c.get("/api/replies").json()) == 3


def test_offers_go_one_by_one_and_respect_no(box):
    for k in range(4):
        box.says("kitne ka", phone=f"91980000001{k}", name="Pa Pb Pc Pd".split()[k])
    box.says("message mat karo", phone="919800000010", name="Pa")
    g = lambda: {x["key"]: [p["name"] for p in x["people"]] for x in box.c.get("/api/rounds").json()["groups"]}
    assert sorted(g()["asked"]) == ["Pb", "Pc", "Pd"]
    ids = [box.one(n)["id"] for n in ("Pa", "Pb", "Pc")]
    r = box.c.post("/api/rounds", json=dict(text="Hi {name}, Holi offer!", people=ids)).json()["id"]
    p = box.c.get(f"/api/rounds/{r}").json()["people"]
    assert [x["text"] for x in p] == ["Hi Pb, Holi offer!", "Hi Pc, Holi offer!"]
    assert (
        box.c.post(f"/api/rounds/{r}/{ids[1]}", json=dict(state="sent")).status_code == 200
        and box.c.post(f"/api/rounds/{r}/{ids[1]}", json=dict(state="sent")).status_code == 409
    )
    assert box.one("Pb")["messages"][-1]["body"] == "Hi Pb, Holi offer!" and "Pb" not in g()["asked"]
    assert box.c.post("/api/rounds", json=dict(text="x", people=[ids[0]])).status_code == 400


def test_two_open_offers_still_mean_one_a_week(box):
    ids = []
    for k, n in enumerate(("Pa", "Pb", "Pc")):
        box.says("kitne ka", phone=f"91980000001{k}", name=n)
        ids.append(box.one(n)["id"])
    new = lambda: box.c.post("/api/rounds", json=dict(text="Hi {name}", people=ids)).json()["id"]
    send = lambda r, i: box.c.post(f"/api/rounds/{r}/{i}", json=dict(state="sent")).status_code
    states = lambda r: [p["state"] for p in box.c.get(f"/api/rounds/{r}").json()["people"]]
    first, second = new(), new()
    assert send(first, ids[0]) == 200
    said = len(box.one("Pa")["messages"])
    assert send(second, ids[0]) == 409 and len(box.one("Pa")["messages"]) == said
    box.says("bag toot gaya", phone="919800000011", name="Pb")
    assert send(second, ids[1]) == 409
    assert states(second) == ["skipped", "skipped", "todo"] and states(first) == ["sent", "skipped", "todo"]
    recent = {r["id"]: r["done"] for r in box.c.get("/api/rounds").json()["recent"]}
    assert recent == {first: 2, second: 2}
    box.t += 8 * 86400
    third = new()
    assert send(third, ids[0]) == 200


def test_an_old_database_is_upgraded(tmp_path):
    import sqlite3
    from app.db import DB, SCHEMA

    old = SCHEMA.replace(", stop INTEGER DEFAULT 0", "").replace(", entries TEXT);", ");")
    c = sqlite3.connect(tmp_path / "o.db")
    c.executescript(old)
    c.execute("INSERT INTO contacts(name,created_at) VALUES('A',1)")
    c.commit()
    c.close()
    assert DB(str(tmp_path / "o.db")).one("SELECT stop FROM contacts")["stop"] == 0


def test_saying_yes_to_a_label_changes_nothing_else(box):
    box.says("bag toot gaya")
    r = box.one()
    box.c.patch(f"/api/contacts/{r['id']}", json=dict(problem=False))
    m = r["messages"][-1]["id"]
    box.c.post(f"/api/messages/{m}/label", json=dict(label="problem"))
    r = box.one()
    assert not r["problem"] and r["messages"][-1]["corrected"]


def test_paste_and_drafts(box):
    r = box.c.post("/api/paste", json=dict(text="red wale kitne ke hai", name="Pinky")).json()
    t = box.c.get("/api/today").json()
    assert t[0]["name"] == "Pinky" and t[0]["draft"] == "Hi Pinky, iska price ₹[amount] hai."
    box.c.post("/api/paste", json=dict(text="price please", contact_id=r["id"]))
    assert box.c.get("/api/today").json()[0]["draft"] == "Hi Pinky, the price is ₹[amount]."
    s = box.c.post("/share", data=dict(text="kal & parso?"), follow_redirects=False)
    assert s.headers["location"] == "/#paste=kal%20%26%20parso%3F"


def test_sign_in(box):
    out = TestClient(box.app, headers={"x-nocap": "1"})
    for p in ("today", "contacts", "contacts/1", "export.csv", "corrections.tsv", "import/x"):
        assert out.get("/api/" + p).status_code == 401
    assert out.post("/api/setup", json=dict(code="abc", name="E", phone="9000000009", pin="111111")).status_code == 409
    assert TestClient(box.app).post("/api/login", json=dict(phone="9000000001", pin="123456")).status_code == 400
    for _ in range(5):
        assert out.post("/api/login", json=dict(phone="9000000001", pin="000000")).status_code == 401
    assert out.post("/api/login", json=dict(phone="9000000001", pin="123456")).status_code == 429
    box.t += 901
    assert (
        out.post("/api/login", json=dict(phone="09000000001", pin="123456")).status_code == 200
        and out.get("/api/today").status_code == 200
    )
    box.c.post("/api/members", json=dict(name="Bo", phone="9000000002", pin="222222"))
    bo = TestClient(box.app, headers={"x-nocap": "1"})
    bo.post("/api/login", json=dict(phone="9000000002", pin="222222"))
    box.c.request("DELETE", "/api/members/2")
    assert bo.get("/api/today").status_code == 401


def test_files_and_csv_are_safe(box):
    assert (
        box.c.get("/").status_code == 200
        and box.c.get("/..%2fapp%2fmain.py").status_code == 404
        and box.c.get("/%2e%2e/requirements.txt").status_code == 404
    )
    box.c.post("/api/contacts", json=dict(name="=HYPERLINK(1)"))
    assert "'=HYPERLINK(1)" in box.c.get("/api/export.csv").text


def test_share_sheet(box):
    r = box.c.post(
        "/share", files=dict(chat=("WhatsApp Chat with Meena.txt", AND.encode(), "text/plain")), follow_redirects=False
    )
    assert r.status_code == 303 and "#import=" in r.headers["location"]
    assert (
        box.c.get("/api/import/" + r.headers["location"].split("=")[1]).json()["title"] == "Meena"
        and not box.c.get("/api/contacts").json()
    )


def test_quiet_list_stays_short(box):
    for k in range(60):
        p = f"9198{k:08d}"
        ts = T - (4 + k % 26) * 86400
        box.crm.add(
            [
                dict(id=f"a{k}", phone=p, name=f"P{k}", ts=ts, body="kitne ka", direction="in"),
                dict(id=f"b{k}", phone=p, ts=ts + 60, body="500", direction="out"),
            ]
        )
    x = box.crm.today()
    assert len(x) == 3 and {c["reason"] for c in x} == {"quiet"}
    box.c.post(f"/api/contacts/{x[0]['id']}/replied", json=dict(text="still need it?"))
    assert len(box.crm.today()) == 2  # nudging one doesn't pull in another today
    id = x[0]["id"]
    for _ in range(2):
        box.t += 4 * 86400
        box.c.post(f"/api/contacts/{id}/replied", json=dict(text="hello?"))
    box.t += 4 * 86400
    assert id not in [c["id"] for c in box.crm.today()]


def test_two_rahuls_stay_two(box):
    def imp(txt, **k):
        x = box.c.post(
            "/api/import", files=dict(file=("WhatsApp Chat with Rahul.txt", txt.encode(), "text/plain"))
        ).json()
        return box.c.post(f"/api/import/{x['token']}", data=dict(me="Me" if "Me" in x["senders"] else "-", **k)).json()

    a, b = (
        "05/01/27, 9:00 am - Rahul: kitne ka hai\n05/01/27, 9:01 am - Me: 500\n",
        "04/01/27, 7:00 pm - Rahul: pack kar do\n",
    )
    one = imp(a)
    r = imp(b)
    assert r["ask"][0]["id"] == one["id"] and len(box.c.get("/api/contacts").json()) == 1
    two = imp(b, same="new")
    assert two["id"] != one["id"] and box.crm.contact(one["id"])["stage"] == "talking"
    assert imp(b + "05/01/27, 7:00 pm - Rahul: ok\n")["id"] == two["id"] and imp(a)["id"] == one["id"]
    assert imp("06/01/27, 7:00 am - Rahul: hi\n", same=str(one["id"]))["id"] == one["id"]


def test_rules_step_in_without_a_model():
    from app.brain import load

    r = load("/nonexistent")
    got = [l for l, _ in r.read(["payment kar diya 1450", "2 kurti pack kar do", "kitne ka hai", "xyz"])]
    assert got == ["payment", "order", "price", None]


def test_works_without_whatsapp_or_model(tmp_path):
    app = create(dict(DB_PATH=str(tmp_path / "n.db"), SETUP_CODE="a", MODEL_DIR=str(tmp_path)), lambda: T)
    c = TestClient(app, headers={"x-nocap": "1"})
    c.post("/api/setup", json=dict(code="a", name="A", phone="9000000001", pin="123456"))
    assert c.post("/webhook", content=b"{}").status_code == 503
    app.state.crm.add([dict(id="1", phone="919811111111", ts=T, body="hi", direction="in", via="webhook")])
    assert c.get("/api/today").json()[0]["reason"] == "reply"


def test_rules_cover_everyday_messages():
    from app.brain import Rules

    want = {
        "salary aane ke baad lunga": "later",
        "parcel abhi tak nahi aaya": "problem",
        "size chhota hai, wapas karna hai": "problem",
        "kal payment kiya tha": "payment",
        "baad mein lunga, month end pe": "later",
    }
    assert {t: Rules().read([t])[0][0] for t in want} == want


@pytest.mark.parametrize(
    "text,claims",
    [
        ("kya payment ho gaya?", 0),
        ("payment ho gaya kya", 0),
        ("payment ho gaya", 1),
        ("maine payment kar diya, mila kya?", 1),
        ("Did you receive the money? I sent it", 1),
        ("kal payment kiya tha", 1),
        ("Did the payment went through?", 0),
    ],
)
def test_a_question_is_not_a_payment(text, claims):
    from app.crm import settle

    assert (settle(text, "payment", 0.95, 0.6)[0] == "payment") == claims


def test_only_finished_payments_count():
    """Every hand-written payment message but one still counts; that one says the screenshot is still coming."""
    from app.crm import settle

    rows = [l.split("\t") for l in open("ml/data/eval_handwritten.tsv", encoding="utf8").read().splitlines()]
    missed = [t for l, t in rows if l == "payment" and settle(t, "payment", 0.95, 0.6)[0] != "payment"]
    assert missed == ["screenshot bhej raha hu payment ka"]
    for t in (
        "paisa pahuncha kya aapko?",
        "payment atak gaya hai bank se",
        "payment reminder mat bhejo",
        "half payment abhi half baad me chalega?",
        "payment nahi ho raha",
        "payment kal karunga",
        "UPI id bhejo, payment karta hu",
    ):
        assert settle(t, "payment", 0.95, 0.6)[0] != "payment", t


@pytest.mark.parametrize(
    "text,label,conf",
    [
        ("kapda phata hua nikla", "enquiry", 0.38),
        ("itna late kyu ho raha hai bhaiya", "status", 0.56),
        ("अभी तक पार्सल नहीं मिला", "status", 0.86),
    ],
)
def test_quiet_complaints_are_caught(text, label, conf):
    from app.crm import settle

    assert settle(text, label, conf, 0.63)[0] == "problem"


def test_money_back_is_always_a_problem():
    from app.crm import settle

    for t in (
        "I want my money back",
        "mera paisa wapas karo",
        "advance wapas chahiye",
        "पैसे वापस चाहिए",
        "refund kab doge",
    ):
        assert settle(t, "not_interested", 0.95, 0.63)[0] == "problem", t
    for t in ("refund ka paisa aa gaya thanks", "refund policy kya hai", "nahi chahiye"):
        assert settle(t, "not_interested", 0.95, 0.63)[0] != "problem", t
    assert settle("payment done hone ke baad hi bhejoge kya", "payment", 0.95, 0.63)[0] is None


def test_a_bare_ok_does_not_hide_what_we_could_not_read(box):
    box.says("wo wali cheez waisi si lagi")
    id = box.one()["id"]
    box.c.post(f"/api/contacts/{id}/send", json=dict(text="ok ji"))
    x = box.c.get("/api/today").json()
    assert "Not sure" in x[0]["why"]
    box.c.post(f"/api/contacts/{id}/send", json=dict(text="kaunsi cheez? photo bhejiye"))
    assert not box.c.get("/api/today").json()


@pytest.mark.parametrize(
    "text,unhappy",
    [("parcel abhi tak nahi aaya", 1), ("still not received", 1), ("order kab aayega", 0), ("kal tak aa jayega na", 0)],
)
def test_overdue_orders_count_as_problems(text, unhappy):
    from app.crm import settle

    assert (settle(text, "status", 0.9, 0.63)[0] == "problem") == unhappy


def test_the_shipped_model():
    from pathlib import Path
    from app.brain import Brain

    p = Path(__file__).parent.parent / "model"
    if not (p / "model.onnx").exists():
        pytest.skip("no model files")
    b = Brain(p)
    got = [l for l, _ in b.read(["payment kar diya", "kitne ka hai", "nahi chahiye", "விலை என்ன?"])]
    assert got == ["payment", "price", "not_interested", None]
    x = [l.split("\t")[1] for l in open("ml/data/eval_handwritten.tsv", encoding="utf8").read().splitlines()][:60]
    assert (
        b.read(x) == b.read(x[::-1])[::-1] == [b.read([t])[0] for t in x]
    )  # company in a batch must not change an answer


@pytest.mark.parametrize(
    "text, label, conf, out",
    [
        *((t, "payment", 0.96, None) for t in ("payment kal kar diya jayega", "paise kal bhej diye jayenge", "papa ne payment kar diya hoga", "payment done karke batata hu", "payment will be sent tomorrow", "aaj raat tak payment done kar dunga", "payment done by evening", "shaam tak bhej di jayegi payment", "address bhej diya", "photo bhej di hai", "address 411001 bhej diya")),
        *((t, "payment", 0.75, "payment") for t in ("just paid", "gpay kar diya", "1450 bhej diya", "kist jama kr di", "2 hazaar bhej diye", "payment done by gpay", "पैसे भेज दिए हैं")),
        *((t, "problem", 0.95, None) for t in ("quality achi hai bahut", "kaam accha kiya aapne", "packing bahut acchi thi", "service achi hai aapki", "very good quality, thank you", "बहुत अच्छा बनाया आपने")),
        *((t, "problem", 0.95, "problem") for t in ("quality achi nahi hai", "packing acchi thi par saree phati hui", "accha hai lekin size chhota", "good morning, my order arrived torn", "good evening sir cloth ka rang utar gaya", "good afternoon delivery boy ne badtameezi ki", "accha kapda bola tha patla nikla", "mast color utar gaya ek dhulai me", "nice bhaiya silai khul gayi", "good morning")),
        ("mujhe ye theek nahi laga", "problem", 0.75, "problem"),
        ("bahut bekaar quality hai", "enquiry", 0.5, "problem"),
    ],
)  # fmt: skip
def test_second_look_at_payments_praise_and_complaints(text, label, conf, out):
    got, sure = settle(text, label, conf, 0.91)
    assert got == out and (out is None or sure >= 0.91)
