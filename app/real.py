import asyncio
import sys
from contextlib import suppress
from time import monotonic

from playwright.async_api import Error, async_playwright
from playwright.async_api import TimeoutError as BrowserTimeout

from . import selectors as dom
from .domain import (
    CAPTCHA,
    DENIED,
    LOGIN,
    Blocked,
    DeskError,
    Results,
    check_access,
    cnki_url,
    row_marker,
)


class RealCNKIEngine:
    def __init__(self, root):
        self.profile = root / "data/browser-profile"
        self.playwright = self.context = self.page = self.cursor = None
        self.recovery = dom.HOME
        self.channel = "msedge" if sys.platform == "win32" else None

    async def browser(self, headed=False):
        if not self.playwright:
            self.playwright = await async_playwright().start()
        if not self.context:
            options = dict(
                user_data_dir=self.profile,
                headless=not headed,
                accept_downloads=True,
                locale="zh-CN",
                viewport={"width": 1440, "height": 960},
            )
            launch = self.playwright.chromium.launch_persistent_context
            try:
                self.context = await launch(channel=self.channel, **options)
            except Error:
                if not self.channel:
                    raise DeskError("浏览器启动失败，请安装 Playwright Chromium 并检查专用配置目录")
                self.context = await launch(**options)
                self.channel = None
            self.context.set_default_timeout(12000)
            self.context.set_default_navigation_timeout(30000)
            self.context.on("close", self.disconnected)
            self.page = (
                self.context.pages[0] if self.context.pages else await self.context.new_page()
            )
        return self.context

    def disconnected(self, context):
        if context == self.context:
            self.context = self.page = self.cursor = None

    async def reset(self):
        if self.context:
            with suppress(Error):
                await self.context.close()
        self.context = self.page = self.cursor = None

    async def close(self):
        await self.reset()
        if self.playwright:
            await self.playwright.stop()
            self.playwright = None

    async def manual(self):
        await self.reset()
        await self.browser(headed=True)
        await self.page.goto(self.recovery, wait_until="domcontentloaded")

    async def resume(self):
        await self.reset()
        self.recovery = dom.HOME

    async def guard(self, page, status=None):
        if cnki_url(page.url):
            self.recovery = page.url
        if status in (418, 429):
            raise Blocked(CAPTCHA)
        if status == 401:
            raise Blocked(LOGIN)
        body = await page.evaluate("() => document.body?.innerText || ''")
        challenge = await page.locator(dom.CHALLENGE).filter(visible=True).count()
        login = await page.locator(dom.LOGIN_FORM).filter(visible=True).count()
        check_access(page.url, await page.title(), body, challenge, login)
        if status == 403:
            raise DeskError(DENIED)

    async def goto(self, page, url):
        response = await page.goto(url, wait_until="domcontentloaded")
        await self.guard(page, response.status if response else None)

    async def snapshot(self, number, previous=None, changing=False):
        limit = monotonic() + 18
        last = None
        while monotonic() < limit:
            await asyncio.sleep(0.4)
            page = self.page
            if self.context.pages and self.context.pages[-1] != page:
                self.page = self.context.pages[-1]
                continue
            try:
                await self.guard(page)
                data = await page.evaluate(dom.SNAPSHOT, dom.LIST)
                rows = data["rows"]
                if data["total"] is None or (not rows and data["total"] != 0):
                    continue
                if data["number"] and data["number"] != number:
                    continue
                if previous and (not rows or row_marker(rows[0]) == previous):
                    continue
                if changing and await page.evaluate(dom.SAME_RESULTS, dom.LIST):
                    continue
                if data == last:
                    return Results(data["total"], rows, number)
                last = data
            except Error as exc:
                if "context was destroyed" not in str(exc).lower():
                    raise
        raise DeskError("翻页或结果校验超时，请核对页码、总数和选择器")

    async def change(self, control):
        await self.page.evaluate(dom.MARK_RESULTS, dom.LIST)
        await control.click()
        return await self.snapshot(1, changing=True)

    async def first(self, session):
        page = self.page
        await self.goto(page, dom.HOME)
        await asyncio.sleep(0.8)
        await self.guard(page)
        if session["scope"] in dom.FIELDS:
            await page.locator(dom.FIELD).click()
            await page.locator(dom.FIELD_OPTION.format(dom.FIELDS[session["scope"]])).first.click()
        field = page.locator(dom.INPUT)
        await field.fill(session["keyword"])
        await field.press("Escape")
        await asyncio.sleep(0.4)
        submit = page.locator(dom.SUBMIT).filter(visible=True).first
        if await submit.count():
            await submit.click()
        else:
            await field.press("Enter")
        result = await self.snapshot(1)
        page = self.page
        if not result.rows:
            return result
        if session["scope"] == "学术期刊":
            journal = page.locator(dom.JOURNALS).filter(visible=True).first
            if not await journal.evaluate(dom.IS_ACTIVE):
                result = await self.change(journal)
        if result.rows and (session["year_from"] or session["year_to"]):
            for key, selector in (("year_from", dom.START), ("year_to", dom.END)):
                if session[key]:
                    field = page.locator(selector).filter(visible=True).first
                    if not await field.count():
                        raise DeskError("未找到年份控件，请调整选择器或清空年份重试")
                    if await field.evaluate("e=>e.tagName") == "SELECT":
                        await field.select_option(str(session[key]))
                    else:
                        await field.fill(str(session[key]))
            result = await self.change(page.locator(dom.APPLY).filter(visible=True).first)
        if result.rows:
            sort = page.locator(dom.SORT[session["sort"]]).filter(visible=True).first
            if not await sort.count():
                raise DeskError("未找到排序控件，请检查知网页面")
            if not await sort.evaluate(dom.IS_ACTIVE):
                result = await self.change(sort)
        return result

    async def search(self, session, number):
        await self.browser()
        try:
            if not self.cursor or self.cursor[:2] != (session["id"], number - 1) or number == 1:
                self.cursor = None
                for extra in self.context.pages:
                    if extra != self.page:
                        await extra.close()
                result = await self.first(session)
                self.cursor = (session["id"], 1, result)
            while self.cursor[1] < number:
                _, current, result = self.cursor
                if not result.rows:
                    raise DeskError("结果已变化，请重新检索")
                if (
                    current == number - 1
                    and session.get("last_marker")
                    and row_marker(result.rows[0]) != session["last_marker"]
                ):
                    raise DeskError("上次缓存的结果顺序已变化，请重新检索")
                await self.guard(self.page)
                button = self.page.locator(dom.NEXT).filter(visible=True).first
                await asyncio.sleep(1)
                await button.click()
                result = await self.snapshot(current + 1, row_marker(result.rows[0]))
                self.cursor = (session["id"], current + 1, result)
            result = self.cursor[2]
            for row in result.rows:
                if row["year"] and not (session["year_from"] or 0) <= int(row["year"]) <= (
                    session["year_to"] or 9999
                ):
                    raise DeskError("年份筛选未生效，请检查知网控件")
            return result
        except DeskError:
            self.cursor = None
            raise
        except Error:
            if self.page and not self.page.is_closed():
                await self.guard(self.page)
            self.cursor = None
            raise DeskError("检索失败，请检查网络、页面控件和登录状态")

    async def download(self, paper, path):
        context = await self.browser()
        existing = set(context.pages)
        page = await context.new_page()
        try:
            if self.page.url == "about:blank":
                await self.goto(self.page, dom.HOME)
                await asyncio.sleep(1)
            await self.goto(page, paper["url"])
            await asyncio.sleep(1)
            await self.guard(page)
            pdf = page.locator(dom.PDF).filter(visible=True).first
            caj = page.locator(dom.CAJ).filter(visible=True).first
            try:
                await pdf.or_(caj).first.wait_for(timeout=10000)
            except BrowserTimeout:
                await self.guard(page)
                raise DeskError("未找到 PDF 或 CAJ 下载入口，请在本地主机核对权限与页面")
            info = await page.evaluate(dom.METADATA, dom.DETAIL)
            button = pdf if await pdf.count() else caj
            async with page.expect_download(timeout=30000) as event:
                await button.click()
            download = await event.value
            if await download.failure():
                raise DeskError("知网下载未完成，请重试")
            await download.save_as(path)
            # Some gateways serve login or subscription HTML as an attachment.
            with path.open("rb") as stream:
                prefix = stream.read(32768)
            if prefix.lstrip().startswith(b"<"):
                check_access(page.url, "", prefix.decode("utf-8", errors="ignore"))
            return {
                k: v for k, v in info.items() if v and (not paper[k] or paper[k] == paper["url"])
            }
        except Error:
            for tab in reversed(context.pages):
                if tab not in existing:
                    await self.guard(tab)
            raise DeskError("未收到完整下载，请在本地主机检查下载页和机构权限")
        finally:
            for tab in context.pages:
                if tab not in existing:
                    with suppress(Error):
                        await tab.close()
