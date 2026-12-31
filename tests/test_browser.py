"""Drives the real pages. Skipped when Playwright or its browser is not installed.

    pip install playwright && playwright install chromium
Set CHROMIUM to use a browser that is already on the computer.
"""

import os
import socket
import threading
import time

import pytest

from app import demo

sync_api = pytest.importorskip("playwright.sync_api")
uvicorn = pytest.importorskip("uvicorn")

EXPORT = """29/12/26, 12:05 am - Nisha: <b>2 kurti</b> pack kar do
29/12/26, 12:06 am - Asha Boutique: ok
"""


@pytest.fixture(scope="module")
def shop(tmp_path_factory):
    path = tmp_path_factory.mktemp("shop") / "demo.db"
    demo.build(str(path))
    os.environ["DB_PATH"] = str(path)
    from app.main import create

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(create(), port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}/"
    server.should_exit = True
    thread.join(5)
    del os.environ["DB_PATH"]


@pytest.fixture(scope="module")
def signed_in(shop):
    with sync_api.sync_playwright() as p:
        try:
            browser = p.chromium.launch(executable_path=os.environ.get("CHROMIUM"))
        except sync_api.Error as e:
            pytest.skip(f"No browser: {e.message.splitlines()[0]}")
        page = browser.new_page(viewport=dict(width=390, height=844))
        page.goto(shop)
        page.fill("[name=phone]", "9000000001")
        page.fill("[name=pin]", "111111")
        page.click("text=Sign in")
        page.wait_for_selector(".line")
        yield browser, page.context.storage_state()
        browser.close()


@pytest.fixture
def page(signed_in, shop):
    browser, state = signed_in
    page = browser.new_page(viewport=dict(width=390, height=844), storage_state=state)
    page.set_default_timeout(30000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: m.type == "error" and "status of 4" not in m.text and errors.append(m.text))
    page.goto(shop)
    page.wait_for_selector(".line")
    yield page
    assert errors == []
    page.close()


def test_money_that_came_is_two_taps_and_can_be_undone(page):
    page.click("text=Money came")
    assert page.input_value("[name=amount]") == "1450"
    page.click("text=Write it down")
    page.click("#toast >> text=Undo")
    page.wait_for_selector(".line.paid")


def test_unclear_money_asks_what_it_was_for(page):
    page.click(".who >> text=Kavya")
    page.click("#open >> text=Money came")
    page.fill("dialog [name=amount]", "500")
    page.click("dialog >> text=Write it down")
    assert page.locator("dialog[open]").count() == 1  # not guessed
    page.click("text=Part of a bigger bill")
    page.fill("dialog [name=total]", "2200")
    page.click("dialog >> text=Write it down")
    page.wait_for_selector("#toast >> text=₹1,700 still to come")
    page.click("#toast >> text=Undo")


def test_a_repeated_payment_is_asked_about(page):
    for _ in range(2):
        page.click(".who >> text=Dev")
        page.click("#open >> text=Money came")
        page.fill("dialog [name=amount]", "640")
        page.click("text=All of what they took")
        page.click("dialog >> text=Write it down")
        page.wait_for_selector("#toast.on, dialog .notice:not([hidden])")
        if page.locator("dialog[open]").count():
            break
        page.click("#open .back")
        page.click("nav >> text=People")
    assert "already wrote ₹640" in page.inner_text("dialog")
    page.click("text=Yes, write another")
    page.wait_for_selector("dialog", state="hidden")


def test_gaps_must_be_filled_before_sending(page):
    page.click('[aria-label="Reply to Meena Aunty"]')
    page.click("dialog >> text=Send on WhatsApp")
    page.wait_for_selector("text=Fill in [amount] first")
    page.fill("dialog .gaps input", "4200")
    assert "₹4200" in page.input_value("dialog textarea")


def test_what_the_owner_types_is_left_alone(page):
    page.click('[aria-label="Reply to Meena Aunty"]')
    page.fill("dialog .gaps input", "$& $1")
    assert "₹$& $1" in page.input_value("dialog textarea")
    page.fill("dialog textarea", "Sizes [M, L]")
    assert page.locator("dialog .gaps input").count() == 0
    page.click("dialog >> text=Send on WhatsApp")
    page.wait_for_selector("text=This is a sample customer")


def test_an_exported_chat_is_shown_as_plain_text(page, tmp_path):
    f = tmp_path / "WhatsApp Chat with Nisha.txt"
    f.write_text(EXPORT)
    page.click("text=Add")
    page.set_input_files("dialog input[type=file]", str(f))
    page.click("text=Add this person")
    page.wait_for_selector("#open h1 >> text=Nisha")
    assert "<b>2 kurti</b>" in page.inner_text("#open")


def test_a_guess_turns_to_ink_when_confirmed(page):
    page.click(".who >> text=Meena Aunty")
    page.click(".guess.pencil")
    page.click("text=Yes: asking the price")
    page.wait_for_selector(".guess.ink")


def test_customer_text_cannot_become_html(page):
    page.click(".who >> text=Farhan")
    page.click("text=Paste a message")
    page.fill("dialog textarea", "<img src=x onerror=alert(1)>")
    page.click("dialog .main")
    page.wait_for_selector(".msgs >> text=<img")
    assert page.locator(".msgs img").count() == 0


@pytest.mark.parametrize("width", [320, 390, 1366])
def test_nothing_runs_off_the_screen(page, width):
    page.set_viewport_size(dict(width=width, height=800))
    for tab in ("Khata", "People", "Shop", "Today"):
        page.click(f"nav >> text={tab}")
        page.wait_for_selector(f'nav [aria-current="page"] >> text={tab}')
        page.wait_for_timeout(150)
        assert page.evaluate("document.documentElement.scrollWidth") <= width
        assert "object" not in page.inner_text("main") and "null" not in page.inner_text("main")


def test_the_computer_view_is_an_open_book(page):
    page.set_viewport_size(dict(width=1366, height=800))
    page.wait_for_selector("#open .msgs")  # the first person is already open
    for tab in ("Khata", "People", "Shop", "Today"):
        page.click(f"nav >> text={tab}")
        page.wait_for_selector(f'nav [aria-current="page"] >> text={tab}')
        tops = page.evaluate("[...document.querySelectorAll('nav button')].map(b => b.getBoundingClientRect().top)")
        assert max(tops) < 400, "the side menu stays together"
    page.click(".who >> text=Farhan")
    page.wait_for_selector("#open .msgs")
    left, right = page.locator("#list").bounding_box(), page.locator("#open").bounding_box()
    assert right["x"] >= left["x"] + left["width"] - 1 and abs(right["y"] - left["y"]) < 2
