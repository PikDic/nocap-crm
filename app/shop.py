"""Routes for the khata, saved replies and offers."""

from typing import List, Literal, Optional

from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field

from .words import rupees


class Money(BaseModel):
    kind: Literal["received", "gave"]
    amount: int = Field(ge=1, le=10**8)
    note: Optional[str] = Field(None, max_length=120)
    total: Optional[int] = Field(None, ge=1, le=10**8)  # the whole bill, when only part of it came
    again: bool = False  # yes, the same amount a second time
    advance: Optional[bool] = None  # money for something not given yet


class Reply(BaseModel):
    title: str = Field(min_length=1, max_length=40)
    body: str = Field(min_length=1, max_length=1000)


class Round(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    people: List[int] = Field(min_length=1, max_length=30)


class Step(BaseModel):
    state: Literal["sent", "skipped"]


def add_routes(app, khata, me, need):
    crm, db = khata.crm, khata.db

    @app.get("/api/khata")
    def book(m=Depends(me)):
        return khata.book()

    @app.post("/api/contacts/{id}/money")
    def money(id: int, b: Money, m=Depends(me)):
        need(id)
        note = (b.note or "").strip() or None
        with db:  # so that two people pressing at once can't both pass the check
            twin = not b.again and khata.twin(id, b.kind, b.amount)
            if twin:
                who = "You" if twin["by"] == m["name"] else twin["by"] or "Someone"
                raise HTTPException(409, f"{who} already wrote {rupees(b.amount)} for them in the last day.")
            if b.kind == "gave":
                event = khata.gave(id, b.amount, m["id"], note)
            else:
                event = khata.received(id, b.amount, m["id"], note, b.total, b.advance)
        return dict(event=event, due=khata.due(id))

    @app.get("/api/replies")
    def replies(m=Depends(me)):
        return khata.replies()

    @app.post("/api/replies")
    def add_reply(b: Reply, m=Depends(me)):
        if len(khata.replies()) >= 30:
            raise HTTPException(400, "That's plenty. Delete one you don't use first.")
        return dict(id=db.run("INSERT INTO replies(title,body) VALUES(?,?)", b.title.strip(), b.body.strip()).lastrowid)

    @app.patch("/api/replies/{id}")
    def edit_reply(id: int, b: Reply, m=Depends(me)):
        if not db.run("UPDATE replies SET title=?,body=? WHERE id=?", b.title.strip(), b.body.strip(), id).rowcount:
            raise HTTPException(404, "That reply is gone")
        return dict(ok=True)

    @app.delete("/api/replies/{id}")
    def drop_reply(id: int, m=Depends(me)):
        db.run("DELETE FROM replies WHERE id=?", id)
        return dict(ok=True)

    @app.get("/api/rounds")
    def rounds(m=Depends(me)):
        def slim(c):
            return dict(id=c["id"], name=c["name"], phone=c["phone"], ask=c["ask"])

        return dict(
            recent=khata.rounds(),
            groups=[dict(key=k, title=t, people=[slim(c) for c in khata.group(k)]) for k, t in khata.GROUPS.items()],
        )

    @app.post("/api/rounds")
    def start(b: Round, m=Depends(me)):
        try:
            return dict(id=khata.start_round(b.text.strip(), b.people, m["id"]))
        except ValueError as e:
            raise HTTPException(400, str(e)) from None

    @app.get("/api/rounds/{id}")
    def one(id: int, m=Depends(me)):
        r = khata.round(id)
        if not r:
            raise HTTPException(404, "That offer is gone")
        return r

    @app.post("/api/rounds/{id}/{contact_id}")
    def step(id: int, contact_id: int, b: Step, m=Depends(me)):
        r = khata.round(id)
        p = r and next((p for p in r["people"] if p["id"] == contact_id), None)
        if not p or not khata.mark(id, contact_id, b.state):
            raise HTTPException(409, "This one is done, or they can't get an offer right now")
        if b.state == "sent" and not crm.linked:  # a connected number reports its own messages
            crm.sent_by_hand(contact_id, p["text"], m["id"])
        return dict(ok=True)
