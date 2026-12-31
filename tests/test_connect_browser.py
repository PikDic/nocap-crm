"""The connect button in a real browser, with the stand-in for Facebook's window. Skipped without Playwright."""

import json
import os

import pytest

from tests.test_service import CHATS, World

sync_api = pytest.importorskip("playwright.sync_api")
sync_api.expect.set_options(timeout=30000)  # GitHub's machines can be slow


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path)
    yield w
    w.close()


def test_from_an_empty_shop_to_a_full_list(world):
    shots = os.environ.get("SHOTS")
    with sync_api.sync_playwright() as p:
        try:
            browser = p.chromium.launch(executable_path=os.environ.get("CHROMIUM"))
        except sync_api.Error as e:
            pytest.skip(f"No browser: {e.message.splitlines()[0]}")
        page = browser.new_page(viewport=dict(width=390, height=844))
        page.set_default_timeout(30000)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: m.type == "error" and "status of 4" not in m.text and errors.append(m.text))

        def shot(name):
            if shots:
                page.wait_for_timeout(250)
                page.screenshot(path=f"{shots}/{name}.png", full_page=True)

        page.goto(world.url)
        page.click("text=Open a new shop")
        for k, v in dict(code="open", name="Asha", phone="9000000001", pin="123456").items():
            page.fill(f"[name={k}]", v)
        page.click("text=Start")
        page.wait_for_selector("text=Let WhatsApp fill it for you")
        shot("c1-empty")
        page.click("text=Connect WhatsApp")
        page.wait_for_selector("#go:not([disabled])")
        shot("c2-connect")

        page.click("#go")  # the owner closes Facebook's window
        page.wait_for_selector("text=Nothing was connected")
        page.wait_for_selector("#go:not([disabled])")

        n = world.fake.do("number", threads=CHATS, contacts=[dict(phone="919811111111", name="Riya Shah")], display_phone_number="+91 98000 12345")
        page.evaluate(f"window.fakeSignup = {json.dumps(n)}")
        page.click("#go")
        page.wait_for_selector("text=Waiting for your past chats")
        world.flow()
        page.wait_for_selector("text=Your past chats are in")
        page.wait_for_selector("text=4 people, 2 to message today")
        shot("c3-connected")
        page.click("text=Open my khata")
        page.wait_for_selector(".who >> text=Riya Shah")
        shot("c4-today")

        # A reply sent from the phone's own WhatsApp needs no tick here
        page.click('[aria-label="Reply to Riya Shah"]')
        page.fill("dialog textarea", "Ji, pack kar diya")
        with page.expect_popup():
            page.click("dialog >> text=Send on WhatsApp")
        page.wait_for_selector("text=It shows up here once you send it")
        world.fake.do("echo", number=n["phone_number_id"], to="919811111111", text="Ji, pack kar diya")
        world.flow()
        page.click("nav >> text=Today")
        sync_api.expect(page.locator("#list .who", has_text="Riya Shah")).to_have_count(0)

        page.click("nav >> text=People")
        page.click(".who >> text=919833333333")
        page.click("text=Not a customer")
        page.wait_for_selector("text=They are a customer")
        page.click(".back")
        sync_api.expect(page.locator("#list .who", has_text="919833333333")).to_have_count(0)
        page.click("text=Not customers")
        page.wait_for_selector(".who >> text=919833333333")

        world.fake.do("remove", number=n["phone_number_id"], reason="PRIMARY_INACTIVITY")
        world.flow()
        page.click("nav >> text=Shop")
        page.wait_for_selector("text=14 days")
        shot("c5-off")
        page.click("nav >> text=Today")
        page.wait_for_selector("text=Connect again")
        for width in (320, 1366):
            page.set_viewport_size(dict(width=width, height=800))
            for path in ("/", "/connect"):
                page.goto(world.url + path)
                page.wait_for_selector("h1")
                assert page.evaluate("document.documentElement.scrollWidth") <= width
        shot("c6-wide")
        assert errors == []
        browser.close()
