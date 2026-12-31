"""Small shared pieces: stage names, times and how money and dates are written."""

from datetime import datetime

from .extract import IST

DAY = 86400
STAGES = dict(new="New", talking="Talking", order="Order", paid="Paid", lost="Not now")
LABELS = ["enquiry", "price", "order", "payment", "status", "problem", "later", "not_interested", "chat"]


def rupees(n):
    s = str(int(n))
    head, tail = s[:-3], s[-3:]
    while len(head) > 2:
        tail = head[-2:] + "," + tail
        head = head[:-2]
    return "₹" + (head + "," if head else "") + tail


def day_end(now):
    return datetime.fromtimestamp(now, IST).replace(hour=23, minute=59, second=59).timestamp()


def nice(ts):
    d = datetime.fromtimestamp(ts, IST)
    return f"{d:%a} {d.day} {d:%b}"


def first_name(contact):
    first = (contact["name"] or "").split(" ")[0]
    return "" if any(ch.isdigit() for ch in first) else first
