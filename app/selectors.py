"""CNKI DOM adaptation points. See THIRD_PARTY_NOTICES.md for sources."""

HOME = "https://www.cnki.net/"
INPUT = "#txt_SearchText"
SUBMIT = ".search-btn"
FIELD = "#DBFieldBox"
FIELDS = {"篇名": "TI$%=|", "作者": "AU$=|", "关键词": "KY$=|"}
FIELD_OPTION = '#DBFieldList a[value="{}"]'
SORT = {"相关度": "#FFD", "发表时间": "#PT", "被引": "#CF"}
JOURNALS = '#CJFQ, [data-id="CJFQ"], a:text-is("学术期刊")'
# Year controls vary by institutional entry. Fail closed if unavailable.
START = '#year_from, #startYear, #datebox1, input[name="startYear"]'
END = '#year_to, #endYear, #datebox2, input[name="endYear"]'
APPLY = "#yearConfirm, .year-range .btn, .year-limit .btn, .year-btn"
NEXT = '#PageNext, .pagesnums a:has-text("下一页"), .pager a:has-text("下一页"), .page-next, .pager .next'
LIST = {
    "rows": "table.result-table-list tbody tr, .result-table tr, #GridCpTable tr, .list-tab tr, .result-list li, .article-list li, .brief-list li",
    "title": 'a.fz14, .title a, a.title, a[href*="kcms2"], [class*="title"] a',
    "authors": ".author, [class*=author]",
    "journal": ".source, [class*=source]",
    "year": ".date, .year, [class*=date], [class*=year]",
    "page": ".pagesnums .cur, .pagesnums .current, .pager .active, .pagesnums [aria-current=page], .countPageMark",
    "count": ".pagerTitleCell, .result-count, #countPageDiv, .result-tit, .search-result-count",
}
DETAIL = {
    "title": ".wx-tit h1, h3.title, h1",
    "authors": "h3.author span a",
    "journal": 'div.top-tip a[href*="navi.cnki.net"], .journal, .source',
    "year": "div.top-tip",
}
PDF = '#pdfDown, #pdfDownLoad, a[href*="a.cnki.net/gw/api/get/pdf/"], a[onclick*="pdf" i], a:has-text("PDF下载"), button:has-text("PDF下载")'
CAJ = '#cajDown, #cajDownLoad, a:has-text("CAJ下载"), button:has-text("CAJ下载")'
CHALLENGE = '#tcaptcha_iframe_dy, iframe[src*="captcha"], .verify-wrap, #captcha'
LOGIN_FORM = 'form[action*="login"] input[type=password], .login-box input[type=password]'
IS_ACTIVE = """el => [el,el.parentElement].some(e =>
    /(^|\\s)(cur|active|selected|current|on|sort-default|sort-down|sort-up)(\\s|$)/i.test(e.className)
    || e.getAttribute('aria-selected') === 'true')"""

SNAPSHOT = r"""s => {
  const text = (node, sel) => node.querySelector(sel)?.innerText.trim() || '';
  const rows = [];
  for (const row of document.querySelectorAll(s.rows)) {
    const a = row.querySelector(s.title);
    if (!a?.innerText.trim() || !a.href) continue;
    const authors = [...row.querySelectorAll('.author a')].map(n=>n.innerText.trim()).filter(Boolean);
    rows.push({title:a.innerText.trim(), url:a.href,
      authors: authors.length ? authors.join('、') : text(row,s.authors),
      journal:text(row,s.journal), year:text(row,s.year).match(/\d{4}/)?.[0] || ''});
  }
  const body = document.body?.innerText || '';
  const count = (text(document,s.count) + ' ' + body).match(/共(?:找到|检索到|有|计)?\s*([\d,，\s]+)\s*条/);
  const total = count ? Number(count[1].replace(/\D/g,'')) :
    (/未找到相关|没有找到相关|未检索到相关/.test(body) ? 0 : null);
  const number = Number(text(document,s.page).match(/\d+/)?.[0]) || null;
  return {total, rows, number};
}"""

METADATA = r"""s => {
 const text = k => document.querySelector(s[k])?.innerText.trim() || '';
 return {title:text('title'), journal:text('journal'),
         authors:[...document.querySelectorAll(s.authors)].map(a=>a.innerText.trim()).join('、'),
         year:text('year').match(/\d{4}/)?.[0] || ''};
}"""

# Handle an AJAX replacement, in-place reorder or full navigation after a filter.
MARK_RESULTS = """s => {
  window.__deskRows = [...document.querySelectorAll(s.rows)].map(e => [e,e.innerText]);
}"""
SAME_RESULTS = """s => {
  const current = [...document.querySelectorAll(s.rows)];
  const old = window.__deskRows;
  return !!old && old.length === current.length &&
    old.every(([e,text],i) => current[i] === e && e.innerText === text);
}"""
