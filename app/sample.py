"""Invented customers, to look around before adding real ones. Their numbers can't exist, so nobody can be messaged."""

import secrets

from .words import DAY

NUMBERS = "9100000000"  # no Indian mobile number starts like this
H = 3600

CHATS = {  # name: messages as (direction, seconds ago, text)
    "Riya Shah": [
        ("in", 5 * H, "Hi, ye blue kurti M size me hai kya"),
        ("out", 4.9 * H, "Haan ji, available hai. 1450 ka hai"),
        ("in", 4 * H, "theek hai pack kar do"),
        ("in", 1 * H, "payment kar diya 1450, check kar lo"),
    ],
    "Farhan": [("in", 26 * H, "saree ki silai khul gayi ek hi din me")],
    "Meena Aunty": [("in", 3 * H, "lehenga ka last price kya hai")],
    "Joseph": [
        ("in", 6 * DAY, "Do you have sherwani in size 40?"),
        ("out", 5.9 * DAY, "Yes, 6500"),
        ("in", 5.8 * DAY, "Let me think about it"),
    ],
    "Kavya": [("in", 5 * DAY, "suit ka rate batao"), ("out", 4.9 * DAY, "2200 ka hai")],
    "Dev": [("in", 2 * DAY, "kal batata hu husband se puch ke"), ("out", 1.999 * DAY, "Theek hai ji")],
    "Sunita": [("in", 4 * DAY, "nahi chahiye, kahin aur se le liya")],
    "Imran Tailors": [("in", 16 * DAY, "10 meter lining bhej do"), ("out", 15.9 * DAY, "Bhej diya bhai")],
    "Lakshmi": [("in", 31 * DAY, "2 blouse piece chahiye"), ("out", 30.9 * DAY, "Ji, pack kar diya")],
}
KHATA = {  # name: lines as (kind, amount, note, seconds ago)
    "Imran Tailors": [
        ("sale", 3200, "Cotton lining", 40 * DAY),
        ("payment", 3200, None, 38 * DAY),
        ("sale", 2800, "Lining, 10 m", 16 * DAY),
        ("payment", 1000, None, 12 * DAY),
    ],
    "Lakshmi": [
        line
        for ago, amount in ((91, 900), (61, 1100), (31, 1050))
        for line in (("sale", amount, "Blouse pieces", ago * DAY), ("payment", amount, None, ago * DAY))
    ],
    "Riya Shah": [("sale", 1800, "Green suit", 47 * DAY), ("payment", 1800, None, 47 * DAY)],
}


def is_sample(phone):
    return bool(phone) and phone.startswith(NUMBERS)


def add(crm, member):
    """Fill an empty shop."""
    db, now = crm.db, crm.clock()
    for n, (name, messages) in enumerate(CHATS.items(), 1):
        phone = f"{NUMBERS}{n:02}"
        for direction, ago, body in messages:
            who = member if direction == "out" else None
            one = dict(id="smp:" + secrets.token_hex(8), phone=phone, name=name, ts=now - ago, body=body)
            crm.add([dict(one, direction=direction, member_id=who, via="paste")])
        with db:
            c = db.one("SELECT id FROM contacts WHERE phone=?", phone)["id"]
            for kind, amount, note, ago in KHATA.get(name, []):
                sql = "INSERT INTO entries(contact_id,kind,amount,note,ts,member_id) VALUES(?,?,?,?,?,?)"
                db.run(sql, c, kind, amount, note, now - ago, member)
            if name in ("Imran Tailors", "Lakshmi"):
                owes = name != "Lakshmi"
                settled = dict(
                    stage="order" if owes else "paid", needs_reply=0, needs_date=0, remind_at=None, amount=None
                )
                db.update("contacts", c, **settled)


def remove(crm):
    return crm.db.run("DELETE FROM contacts WHERE phone LIKE ?", NUMBERS + "%").rowcount
