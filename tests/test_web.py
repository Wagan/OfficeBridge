# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 16.12.2026
from playwright.sync_api import expect, sync_playwright


def test_edge(service, client):
    url, _, password, _ = service
    errors = []
    interrupt = False

    # HTTPX проверяет именно тестовый сертификат. Хранилище доверия Windows не меняется.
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
        page = browser.new_page()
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
        page.once("dialog", lambda dialog: dialog.accept("копия.txt"))
        page.get_by_text("Восстановить", exact=True).click()
        expect(page.locator("#list")).to_contain_text("Корзина пуста")
        page.click("[data-tab=files]")
        expect(page.locator("#list")).to_contain_text("копия.txt")
        page.click("#exit")
        expect(page.locator("#signin")).to_be_visible()
        assert not errors
        browser.close()
