# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 16.12.2026
import hashlib

import httpx
from playwright.sync_api import expect, sync_playwright

from agent.office_sync import Agent


def test_edge(service, client):
    url, _, password, _ = service
    errors = []
    interrupt = False

    # HTTPX verifies the test certificate without changing Windows trust settings.
    def forward(route):
        nonlocal interrupt
        req = route.request
        if not req.url.startswith(url + "/"):
            route.abort()
            return
        if interrupt and req.url == url + "/api/state":
            interrupt = False
            route.abort("connectionreset")
            return
        headers = req.all_headers()
        client.cookies.clear()
        response = client.request(req.method, req.url, headers=headers,
                                  content=req.post_data_buffer)
        assert response.headers["cache-control"] == "no-store"
        route.fulfill(status=response.status_code, headers=dict(response.headers), body=response.content)

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(locale="ru-RU")
        page.set_default_timeout(5000)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.route("**/*", forward)
        page.goto(url)
        assert page.evaluate("""async () => {
          for (const n of [0, 1, 55, 56, 63, 64, 65, 1048575, 1048576, 1048635]) {
            const bytes = Uint8Array.from({length:n}, (_, i) => i % 251);
            const ref = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
            const hex = Array.from(ref, b => b.toString(16).padStart(2, "0")).join("");
            if (await hash(new Blob([bytes])) !== hex) return false;
          }
          return true;
        }""")
        page.fill("#signin [name=login]", "admin")
        page.fill("#signin [name=password]", password)
        page.click("#signin button")
        expect(page.locator("#who")).to_contain_text("Администратор")
        interrupt = True
        page.reload()
        expect(page.locator("#notice")).to_contain_text("Повторное подключение")
        expect(page.locator("#workspace")).to_be_visible(timeout=7000)
        expect(page.locator("#notice")).to_be_hidden()
        page.once("dialog", lambda dialog: dialog.accept("Тест"))
        page.click("#folder")
        page.get_by_text("📁 Тест").click()
        page.set_input_files("#picker", {"name": "отчёт.txt", "mimeType": "text/plain", "buffer": b"demo"})
        expect(page.locator("#list")).to_contain_text("отчёт.txt")
        with page.expect_download() as downloaded:
            page.get_by_text("Скачать", exact=True).click()
        assert downloaded.value.path().read_bytes() == b"demo"
        page.once("dialog", lambda dialog: dialog.accept())
        page.get_by_text("В корзину", exact=True).click()
        expect(page.locator("#list")).to_contain_text("пока нет файлов")
        page.click("[data-tab=trash]")
        expect(page.locator("#binControls")).to_be_visible()
        expect(page.locator("#capacity rect")).to_have_count(4)
        expect(page.locator("#breakdown .trash_bytes")).to_contain_text("4")
        page.fill("#binLimit", "16")
        page.fill("#binDays", "9")
        page.uncheck("#binAuto")
        for code in ("en", "hy", "ru"):
            page.select_option("#language", code)
            assert page.input_value("#binDays") == "9"
            assert page.input_value("#binLimit") == "16"
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.click("#policy button")
        expect(page.locator("#notice")).to_contain_text("сохранены")
        page.click("#refresh")
        expect(page.locator("#binAuto")).not_to_be_checked()
        page.once("dialog", lambda dialog: dialog.dismiss())
        page.click("#emptyTrash")
        page.once("dialog", lambda dialog: dialog.accept("копия.txt"))
        page.get_by_text("Восстановить", exact=True).click()
        expect(page.locator("#list")).to_contain_text("Корзина пуста")
        page.click("[data-tab=files]")
        expect(page.locator("#list")).to_contain_text("копия.txt")
        page.once("dialog", lambda dialog: dialog.accept())
        page.get_by_text("В корзину", exact=True).click()
        expect(page.locator("#list")).to_contain_text("пока нет файлов")
        page.click("[data-tab=trash]")
        page.once("dialog", lambda dialog: dialog.accept())
        page.click("#emptyTrash")
        expect(page.locator("#emptyTrash")).to_be_disabled()
        expect(page.locator("#breakdown .trash_bytes")).to_contain_text("0")
        # Reset this shared fixture to the initial policy.
        page.fill("#binLimit", "1024")
        page.fill("#binDays", "30")
        page.check("#binAuto")
        page.once("dialog", lambda dialog: dialog.accept())
        page.click("#policy button")
        expect(page.locator("#notice")).to_contain_text("сохранены")
        page.click("#exit")
        expect(page.locator("#signin")).to_be_visible()
        assert not errors
        browser.close()


def test_conflict_refresh_order(service, admin, tmp_path):
    url, context, _, db = service
    token = admin.post("/api/token").json()["token"]
    share, profile = tmp_path / "share", tmp_path / "profile"
    share.mkdir()
    profile.mkdir()
    agent = Agent(url, token, share, profile / "state.json", str(db.parent / "localhost.crt"), log=lambda _: None)
    file = share / "test.txt"
    file.write_bytes(b"base")
    agent.cycle()
    requests, errors = [], []

    with httpx.Client(verify=context, trust_env=False) as http, sync_playwright() as pw:
        def forward(route):
            request = route.request
            if not request.url.startswith(url + "/"):
                route.abort()
                return
            http.cookies.clear()
            response = http.get(request.url, headers=request.all_headers())
            assert response.headers["cache-control"] == "no-store"
            requests.append(request.url[len(url):])
            route.fulfill(status=response.status_code, headers=dict(response.headers), body=response.content)

        browser = pw.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page()
        page.set_default_timeout(6000)
        page.context.add_cookies([{"name": "__Host-officebridge", "value": admin.cookies["__Host-officebridge"],
                                   "url": url + "/", "secure": True, "httpOnly": True}])
        page.route("**/*", forward)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(url)
        expect(page.locator("#list")).to_contain_text(file.name)

        # Hold a real response until a newer refresh has rendered the conflict.
        page.evaluate("""() => {
            const original = window.fetch;
            window.fetch = async (...args) => {
                const response = await original(...args);
                if (args[0] === "/api/state" && !window.releaseOld)
                    await new Promise(resolve => window.releaseOld = resolve);
                return response;
            };
            window.oldRefresh = refresh();
        }""")
        page.wait_for_function("() => !!window.releaseOld")
        before = admin.get("/api/state").json()
        admin.post("/api/upload", params={"replace": before["entries"][0]["id"]}, content=b"web",
                   headers={"X-Name": file.name, "X-Revision": str(before["revision"]),
                            "X-SHA256": hashlib.sha256(b"web").hexdigest()}).raise_for_status()
        file.write_bytes(b"local")
        agent.cycle()
        latest = admin.get("/api/state").json()
        assert len(latest["entries"]) == 2
        assert {(share / row["name"]).read_bytes() for row in latest["entries"]} == {b"web", b"local"}
        listing = page.locator("#list .item")
        requests.clear()
        page.click("#refresh")
        expect(listing).to_have_count(2)
        assert requests == ["/api/state"]
        page.evaluate("async () => { window.releaseOld(); await window.oldRefresh; }")
        assert page.evaluate("state.revision") == latest["revision"]
        expect(listing).to_have_count(2)

        session = page.context.new_cdp_session(page)
        for bypass in (False, True):
            requests.clear()
            with page.expect_navigation():
                session.send("Page.reload", {"ignoreCache": bypass})
            expect(listing).to_have_count(2)
            assert requests.index("/locales") < requests.index("/api/state")
            assert requests.count("/api/state") == 1
            assert page.evaluate("state.revision") == latest["revision"]
            for row in latest["entries"]:
                expect(page.locator("#list")).to_contain_text(row["name"])
        assert not errors
        browser.close()
