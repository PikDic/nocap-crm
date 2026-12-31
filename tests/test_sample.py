"""The sample shop, the reasons on the Today list, and the odd corners of WhatsApp's messages."""

import pytest

from app import sample
from app import whatsapp as wa
from app.today import reason_for
from tests.test_app import Box

DAY = 86400
NOW = 1_800_000_000
PERSON = dict(
    says_paid=0, problem=0, needs_reply=0, stage="talking", ask_label="price", remind_at=None, needs_date=0, stop=0,
    last_in=NOW - 5 * DAY, last_out=NOW - 4 * DAY,
)  # fmt: skip


@pytest.fixture
def box(tmp_path):
    return Box(tmp_path)


def test_sample_shop_comes_and_goes(box):
    real = box.c.get
    assert box.c.post("/api/sample", json={}).status_code == 200
    me = real("/api/me").json()
    assert me["sample"] and me["people"] == len(sample.CHATS)
    book = real("/api/khata").json()
    assert book["owed"] == 1800
    assert box.c.post("/api/sample", json={}).status_code == 409  # never on top of anybody
    kept = box.c.post("/api/contacts", json=dict(name="Real One", phone="9812345678")).json()["id"]
    assert box.c.delete("/api/sample").status_code == 200
    assert [c["id"] for c in real("/api/contacts").json()] == [kept]
    assert not real("/api/me").json()["sample"] and real("/api/khata").json()["recent"] == []


def test_sample_people_cannot_be_messaged(box):
    box.c.post("/api/sample", json={})
    for c in box.c.get("/api/contacts").json():
        assert box.c.post(f"/api/contacts/{c['id']}/open", json=dict(text="hi")).status_code == 400
        assert not box.c.get(f"/api/contacts/{c['id']}").json()["can_send"]
        assert box.c.post(f"/api/contacts/{c['id']}/send", json=dict(text="hi")).status_code == 409
    assert box.cloud.sent == []


@pytest.mark.parametrize(
    "change, tries, nudge, want",
    [
        ({}, 1, None, "quiet"),
        (dict(says_paid=1, problem=1), 0, None, "paid"),
        (dict(problem=1, needs_reply=1), 0, None, "problem"),
        (dict(needs_reply=1), 0, None, "reply"),
        (dict(needs_reply=1, stage="lost", ask_label="not_interested"), 0, None, None),  # said no long ago
        (dict(needs_reply=1, stage="lost", ask_label="not_interested", last_in=NOW - DAY), 0, None, "no"),
        (dict(remind_at=NOW - 60), 0, None, "due"),
        (dict(remind_at=NOW + 3 * DAY), 0, None, None),
        (dict(needs_date=1), 0, None, "date"),
        ({}, 3, None, None),  # three tries is enough
        (dict(stop=1), 0, ("owes", "x"), None),
        (dict(stage="paid"), 0, ("again", "x"), "again"),
        (dict(last_out=NOW - 20 * DAY, last_in=NOW - 21 * DAY), 0, None, None),  # gone cold
    ],
)
def test_reason(change, tries, nudge, want):
    r = reason_for(dict(PERSON, **change), NOW, tries, nudge)
    assert (r and r.name) == want


@pytest.mark.parametrize("junk", [{}, {"entry": []}, {"entry": [{"changes": []}]}, {"entry": [{"changes": [{"value": {}}]}]}])
def test_empty_webhooks_are_nothing(junk):
    assert wa.parse(junk) == []


def test_cloud_reports_what_whatsapp_says(monkeypatch):
    import httpx

    cloud = wa.Cloud("t", "P1", "v26.0")
    seen = []

    def handler(request):
        seen.append(request)
        ok = b"fine" in request.content
        return httpx.Response(200 if ok else 400, json=dict(messages=[dict(id="w1")]) if ok else dict(error=dict(message="No")))

    real = httpx.Client
    monkeypatch.setattr(httpx, "post", lambda url, **k: real(transport=httpx.MockTransport(handler)).post(url, **k))
    assert cloud.send("fine", phone="919812345678") == "w1"
    assert cloud.send("fine", user_id="IN.1") == "w1" and b"recipient" in seen[-1].content
    with pytest.raises(wa.SendError):
        cloud.send("bad", phone="919812345678")
