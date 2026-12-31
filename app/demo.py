"""python -m app.demo: a shop with invented people and a team of three. Refuses to touch an existing database."""

import os
import sys

from . import sample
from .khata import STARTERS
from .main import create, pin_hash

TEAM = (("Asha", "919000000001", "111111"), ("Bilal", "919000000002", "222222"), ("Chitra", "919000000003", "333333"))


def build(path):
    crm = create(dict(os.environ, DB_PATH=path)).state.crm
    for name, phone, pin in TEAM:
        crm.db.run("INSERT INTO members(name,phone,pin) VALUES(?,?,?)", name, phone, pin_hash(pin))
    for title, body in STARTERS:
        crm.db.run("INSERT INTO replies(title,body) VALUES(?,?)", title, body)
    crm.setting("business", "Asha Boutique")
    crm.setting("upi", "ashaboutique@example")
    sample.add(crm, 1)
    return crm


if __name__ == "__main__":
    path = os.environ.get("DB_PATH", "demo.db")
    if os.path.exists(path):
        sys.exit(f"{path} already exists. Delete it first or set DB_PATH.")
    build(path)
    print(f"Demo ready in {path}. Sign in with 9000000001 and PIN 111111.")
