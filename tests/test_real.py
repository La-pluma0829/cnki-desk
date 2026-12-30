"""No external requests. The browser integration test uses intercepted fixture pages."""

import asyncio
from pathlib import Path

import pytest
from playwright.async_api import async_playwright

from app.domain import Blocked, DeskError
from app.real import RealCNKIEngine, check_access


@pytest.mark.parametrize(
    "url,title,text,exc,reason",
    [
        ("https://login.cnki.net/", "", "", Blocked, "需要重新登录"),
        ("https://kns.cnki.net/verify", "", "", Blocked, "等待人工验证"),
        ("", "安全验证", "", Blocked, "等待人工验证"),
        ("", "", "登录已过期", Blocked, "需要重新登录"),
        ("", "", "机构未订购该资源", DeskError, "当前文献无下载权限"),
    ],
)
def test_access(url, title, text, exc, reason):
    with pytest.raises(exc, match=reason):
        check_access(url, title, text)


def test_normal_result_title():
    check_access("https://kns.cnki.net/", "知网", "登录 注册 机器学习验证码识别方法")


HOME = """<input id="txt_SearchText"><button class="search-btn" onclick="location.href='/results'">检索</button>"""
RESULTS = """
<span>共找到 2 条结果</span><a id="FFD" class="active">相关度</a>
<div class="pagesnums"><span class="cur">1</span></div>
<table class="result-table-list"><tbody><tr>
<td><a class="fz14" href="/detail">试验甲</a></td>
<td class="author"><a>张三</a> <a>李四</a></td><td class="date">2025-05</td>
<td class="source"><a>学报</a></td></tr></tbody></table>
<button id="PageNext" onclick="go()">下一页</button>
<script>
function go(){
 document.querySelector('.cur').textContent='2'
 setTimeout(()=>{
 document.querySelector('table').remove()
 document.body.insertAdjacentHTML('beforeend','<ul class="result-list"><li><span class="title"><a href="/detail2">试验乙</a></span><span class="author">王五</span><span class="source">期刊</span><span class="year">2026</span></li></ul>')
 },600)
}
</script>"""
DETAIL = """<div class="wx-tit"><h1>试验甲</h1></div>
<h3 class="author"><span><a>张三</a></span></h3>
<a id="pdfDown" href="/file">PDF下载</a>"""


def test_chromium_fixture(tmp_path):
    async def run():
        async with async_playwright() as pw:
            if not Path(pw.chromium.executable_path).exists():
                pytest.skip("Install Playwright Chromium for local DOM integration")
        engine = RealCNKIEngine(tmp_path)
        engine.channel = None
        files = {
            "/": HOME,
            "/results": RESULTS,
            "/detail": DETAIL,
            "/guard": "<title>安全验证</title>",
        }

        async def respond(route):
            path = route.request.url.split("cnki.net")[-1]
            if path == "/file":
                await route.fulfill(
                    body=b"%PDF-fixture",
                    content_type="application/pdf",
                    headers={"Content-Disposition": "attachment; filename=test.pdf"},
                )
            else:
                await route.fulfill(
                    body=files.get(path, ""), content_type="text/html; charset=utf-8"
                )

        try:
            context = await engine.browser()
            await context.route("**/*", respond)
            s = dict(
                id=1, scope="主题", keyword="试验", sort="相关度", year_from=None, year_to=None
            )
            first = await engine.search(s, 1)
            assert first.total == 2 and first.rows[0]["authors"] == "张三、李四"
            assert first.rows[0]["journal"] == "学报" and first.rows[0]["year"] == "2025"
            second = await engine.search(s, 2)
            assert second.number == 2 and second.rows[0]["title"] == "试验乙"
            assert second.rows[0]["year"] == "2026"
            paper = dict(first.rows[0], authors="")
            info = await engine.download(paper, tmp_path / "download")
            assert info == {"authors": "张三"}
            assert (tmp_path / "download").read_bytes() == b"%PDF-fixture"
            with pytest.raises(Blocked, match="等待人工验证"):
                await engine.goto(engine.page, "https://www.cnki.net/guard")
        finally:
            await engine.close()

    asyncio.run(run())
