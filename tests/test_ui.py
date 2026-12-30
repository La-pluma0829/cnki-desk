"""Exercise the static UI against the mock API with no listening network port."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from playwright.sync_api import expect, sync_playwright

from app.main import create_app


@pytest.mark.parametrize("protected", [False, True])
def test_interactive_reader(tmp_path, monkeypatch, protected):
    if protected:
        monkeypatch.setenv("CNKI_DESK_API_TOKEN", "browser-test")
    auth = {"Authorization": "Bearer browser-test"} if protected else {}
    with (
        TestClient(create_app(tmp_path, "mock"), base_url="http://localhost") as client,
        sync_playwright() as pw,
    ):
        if not Path(pw.chromium.executable_path).exists():
            pytest.skip("Install Playwright Chromium to exercise the UI")
        browser = pw.chromium.launch()
        page = browser.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))

        def handle(route):
            req = route.request
            assert req.url.startswith("http://localhost/")
            assert "browser-test" not in req.url
            if "/api/" not in req.url:
                assert "authorization" not in req.headers
            response = client.request(
                req.method, req.url, headers=req.headers, content=req.post_data_buffer
            )
            route.fulfill(
                status=response.status_code, headers=dict(response.headers), body=response.content
            )

        page.route("**/*", handle)
        page.goto("http://localhost/")
        if protected:
            page.locator("#credential").fill("incorrect")
            page.locator("#login button").click()
            expect(page.locator("#loginMessage")).to_contain_text("令牌无效")
            page.locator("#credential").fill("browser-test")
            page.locator("#login button").click()
        expect(page.locator("#health")).to_contain_text("模拟模式")
        page.locator('[name="keyword"]').fill("数字教育")
        page.locator(".gold").click()
        expect(page.locator("#summary")).to_contain_text("CNKI 共 67 条")
        page.locator('#query [name="sort"]').select_option(label="发表时间")
        expect(page.locator("#status")).to_contain_text("发表时间")
        assert len(client.get("/api/sessions", headers=auth).json()) == 2
        page.locator('#pager [data-id="2"]').first.click()
        expect(page.locator("tbody td").first).to_have_text("11")
        page.locator('[data-act="fetch"]').first.click()
        page.locator('nav a[href="#reading"]').click()
        expect(page.locator("#list")).to_contain_text("已保存到本地", timeout=7000)
        page.locator('nav a[href="#library"]').click()
        with page.expect_download() as download:
            page.locator('#papers [data-act="download"]').first.click()
        assert download.value.suggested_filename.endswith(".pdf")
        assert download.value.path().read_bytes().startswith(b"%PDF")
        page.locator('#papers [data-act="read"]').first.click()
        expect(page.locator("#viewer iframe")).to_be_visible()
        page.locator('[data-act="next"]').click()
        expect(page.locator("#progress")).to_have_value("2")
        page.locator("#annotations textarea").fill("第二页")
        page.locator("#annotations button").click()
        expect(page.locator("#toast")).to_contain_text("已保存")
        paper = client.get("/api/library", headers=auth).json()[0]
        assert paper["notes"] == "第二页" and paper["progress"] == 2
        page.set_viewport_size({"width": 375, "height": 780})
        for link in page.locator("nav a").all():
            link.click()
            assert page.evaluate("document.body.scrollWidth") <= 375
        assert not errors
        browser.close()
