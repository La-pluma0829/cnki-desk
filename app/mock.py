import asyncio
from hashlib import sha256

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen.canvas import Canvas

from .domain import CAPTCHA, DENIED, LOGIN, Blocked, DeskError, Results


def sample_pdf(path, paper):
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    pdf = Canvas(str(path), invariant=True, pagesize=(595, 842))
    pdf.setTitle(paper["title"])
    for index, section in enumerate(("研究背景", "研究方法", "讨论与展望"), 1):
        pdf.setFillColorRGB(0.08, 0.25, 0.24)
        pdf.setFont("Helvetica-Bold", 12)
        pdf.drawString(
            60,
            776,
            f"CNKI-DESK    /    SAMPLE PAPER                                     0{index}    /    03",
        )
        pdf.line(60, 755, 535, 755)
        pdf.setFont("STSong-Light", 19)
        for i in range(3):
            pdf.drawString(60, 700 - 30 * i, paper["title"][i * 23 : (i + 1) * 23])
        pdf.setFont("STSong-Light", 12)
        pdf.drawString(60, 585, "    ".join(paper[k] for k in ("authors", "journal", "year"))[:38])
        pdf.setFont("STSong-Light", 16)
        pdf.drawString(60, 515, section)
        pdf.setFont("STSong-Light", 13)
        pdf.drawString(60, 470, "这是本地生成的模拟文献，仅供测试阅读、笔记与文件交付。")
        pdf.drawString(60, 440, "试着记下当前页码，再从文献库打开这篇文章。")
        pdf.setFont("Helvetica", 10)
        pdf.drawString(60, 60, "MOCK   /   " + sha256(paper["url"].encode()).hexdigest()[:20])
        pdf.showPage()
    pdf.save()


class MockCNKIEngine:
    delay = 0.22

    def __init__(self):
        self.cleared = set()

    def challenge(self, key, message):
        if key not in self.cleared:
            self.pending = key
            raise Blocked(message)

    async def search(self, session, page):
        await asyncio.sleep(self.delay)
        kw = session["keyword"]
        if kw == "登录" and page == 1:
            self.challenge(session["id"], LOGIN)
        if kw == "验证" and page == 2:
            self.challenge(session["id"], CAPTCHA)
        if kw == "重复" and page == 2:
            page = 1
        start = session["year_from"] or min(2018, session["year_to"] or 2026)
        end = session["year_to"] or max(2026, start)
        seed = sha256(f"{kw}-{session['scope']}".encode()).hexdigest()[:12]
        topics = [
            "影响因素及作用路径",
            "区域差异与演变趋势",
            "政策评估与实践启示",
            "理论框架与实证分析",
            "数字化转型中的机遇与挑战",
            "多维测度与国际比较",
        ]
        rows = []
        for i in range(0 if kw == "空结果" else 67):
            rows.append(
                dict(
                    title=f"{kw}的{topics[i % 6]}——基于第{i // 6 + 1}轮调查数据",
                    authors=["陈思远、周文", "张晓林", "刘洋、王宁", "李悦、赵青"][i % 4],
                    journal=["教育研究", "社会科学前沿", "管理评论", "经济学动态", "大学学报"][
                        i % 5
                    ],
                    year=str(end - (i * 7 + i // 4) % (end - start + 1)),
                    url=f"https://kns.cnki.net/kcms2/article/abstract?filename=mock-{seed}-{i}",
                )
            )
        if session["sort"] == "发表时间":
            rows.sort(key=lambda row: row["year"], reverse=True)
        elif session["sort"] == "被引":
            rows.reverse()
        return Results(len(rows), rows[(page - 1) * 10 : page * 10], page)

    async def download(self, paper, path):
        await asyncio.sleep(self.delay)
        if paper["title"].startswith("无权限") or "denied" in paper["url"]:
            raise DeskError(DENIED)
        if paper["title"].startswith("下载验证"):
            self.challenge(paper["url"], CAPTCHA)
        sample_pdf(path, paper)
        return {}

    async def manual(self):
        pass

    async def resume(self):
        self.cleared.add(getattr(self, "pending", None))

    async def close(self):
        pass
