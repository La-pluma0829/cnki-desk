'use strict'
const $ = (selector) => document.querySelector(selector)
const esc = (value) =>
  String(value ?? '').replace(
    /[&<>"']/g,
    (c) =>
      ({
        '&': '&amp;',
        '<': '&lt;',
        '>': '&gt;',
        '"': '&quot;',
        "'": '&#39;',
      })[c],
  )
const fields = (selector) => Object.fromEntries(new FormData($(selector)))
const button = (action, label, id = '', style = '') =>
  `<button class="${style}" data-act="${action}" data-id="${id}">${label}</button>`
const url = (id) => '/api/papers/' + id
const record = (id, data) => api(url(id), data, 'PATCH')
let session,
  page = 1,
  view,
  paper,
  timer,
  health,
  searching = false,
  preview,
  savedSettings,
  accessToken,
  login,
  renderId = 0

function toast(message) {
  $('#toast').textContent = message
  $('#toast').hidden = false
  clearTimeout(timer)
  timer = setTimeout(() => ($('#toast').hidden = true), 4000)
}

function askToken() {
  const dialog = $('#login')
  const input = $('#credential')
  $('#loginMessage').textContent = accessToken ? '令牌无效，请重新输入' : '请输入工作台访问令牌'
  dialog.oncancel = () => { input.value = '' }
  dialog.showModal()
  return new Promise((resolve) => {
    dialog.onclose = () => {
      accessToken = input.value.trim()
      input.value = ''
      login = null
      resolve()
    }
  })
}

async function request(path, options = {}) {
  while (true) {
    const sent = accessToken
    const headers = { 'Content-Type': 'application/json' }
    if (sent) headers.Authorization = 'Bearer ' + sent
    const response = await fetch(path, { ...options, headers, mode: 'same-origin', redirect: 'error' })
    if (response.status !== 401) return response
    if (sent === accessToken) await (login ??= askToken())
    if (!accessToken) throw new Error('请刷新页面后重新登录')
  }
}

async function api(path, data, method = data === undefined ? 'GET' : 'POST') {
  const res = await request(path, { method, body: JSON.stringify(data) })
  const result = await res.json()
  if (!res.ok)
    throw new Error(
      typeof result.detail === 'string' ? result.detail : result.detail?.[0]?.msg || '请检查输入',
    )
  return result
}

function fill(form, data) {
  for (const field of $(form).elements) {
    if (!field.name) continue
    if (field.type === 'checkbox') field.checked = !!data[field.name]
    else field.value = data[field.name] ?? ''
  }
}

function bindForm(selector, handler) {
  $(selector).onsubmit = async (event) => {
    event.preventDefault()
    try {
      await handler(fields(selector))
    } catch (error) {
      toast(error.message)
    }
  }
}

async function monitor() {
  health = await api('/api/health')
  $('#health').textContent =
    (health.engine === 'mock' ? '模拟模式' : '本地主机在线') +
    (health.auth ? ' · 暂停' : health.busy ? ' · 处理中' : ' · 就绪')
  $('#health').classList.toggle('warn', !!health.auth)
  $('#alert').hidden = !health.auth
  $('#reason').textContent = health.auth
  $('#guide').textContent =
    health.engine === 'mock'
      ? '模拟演练，可直接恢复任务。'
      : '请通过远程桌面在本地主机浏览器中完成登录或验证。'
  $('#alert [data-act=manual]').textContent = health.headed ? '重新打开浏览器' : '在本地主机打开浏览器'
}

function showResults(data) {
  const signature = JSON.stringify(data)
  if (signature === $('#results')._signature) return
  $('#results')._signature = signature
  session = data.session
  page = data.page
  const s = session
  $('#summary').textContent = s.cached_pages
    ? `已缓存第 ${s.cached_pages === 1 ? '1' : '1—' + s.cached_pages} 页，CNKI 共 ${s.total} 条`
    : '尚未缓存'
  const state = {
    done: s.exhausted ? '已读取全部结果' : '本轮预读完成',
    paused: '已暂停',
    error: '读取失败',
    running: '正在读取第 ' + (s.cached_pages + 1) + ' 页',
    idle: '等待中',
  }
  $('#status').textContent =
    `${s.keyword} · ${s.scope} · ${s.sort} · 已缓存 ${s.cached_items} 条 · ${state[s.status]} ${s.reason}`
  $('#controls').hidden = !!s.exhausted
  $('[data-act=pause]').hidden = s.status !== 'running'
  $('[data-act=resume]').hidden = !['paused', 'error'].includes(s.status)
  $('[data-act=more]').hidden = s.status !== 'done'
  const rows = data.items
    .map((r) => {
      const saved = r.nec_status === '已保存到本地'
      const actions = saved
        ? button('read', '阅读', r.paper_id, 'primary')
        : button(
            'fetch',
            r.nec_status === '排队中' || r.nec_status === '下载中' ? r.nec_status : '获取全文',
            r.id,
            'primary',
          )
      return `<tr><td>${r.rank}</td><td><a href="${esc(r.url)}" target="_blank" rel="noopener noreferrer" title="在本机浏览器打开知网原文">${esc(r.title)}</a></td>
      <td>${esc(r.authors) || '—'}</td><td>${esc(r.journal) || '—'}</td><td>${esc(r.year) || '—'}</td>
      <td>${r.reading ? '<small>已加入</small>' : button('save', '＋ 待读', r.id)} ${actions}
      ${r.nec_status && !saved && r.nec_status !== '待获取' ? `<div class="meta">${esc(r.nec_status)}</div>` : ''}</td></tr>`
    })
    .join('')
  $('#results').innerHTML = rows
    ? `<table><thead><tr><th>序号</th><th>题名 · 本机打开原文</th><th>作者</th><th>期刊 / 来源</th><th>年份</th><th>操作 · 本地主机</th></tr></thead><tbody>${rows}</tbody></table>`
    : `<div class="welcome">${esc(s.reason || (s.total === 0 ? '没有符合条件的文献' : '正在读取题录…'))}</div>`
  const pages = []
  if (page > 1) pages.push(button('page', '上一页', page - 1))
  for (let n = 1; n <= s.cached_pages; n++) {
    if (n === 1 || n === s.cached_pages || Math.abs(n - page) <= 2)
      pages.push(button('page', n, n, n === page ? 'active' : ''))
    else if (Math.abs(n - page) === 3) pages.push('…')
  }
  if (page < s.cached_pages) pages.push(button('page', '下一页', page + 1))
  $('#pager').innerHTML = pages.join('')
}

async function cached(n = page, restore = false, sid = session?.id) {
  if (!sid) return
  const before = session,
    oldPage = page
  const data = await api(`/api/sessions/${sid}?page=${n}`)
  if (!restore && (searching || before !== session || page !== oldPage)) return
  if (restore) fill('#query', data.session)
  showResults(data)
  $('#history').value = sid
}

async function historyList(restore = false) {
  const all = await api('/api/sessions')
  $('#history').innerHTML =
    '<option value="">检索历史</option>' +
    all
      .map(
        (s) =>
          `<option value="${s.id}">#${s.id} · ${esc(s.keyword)} · ${s.sort} · ${s.created.slice(0, 10)}</option>`,
      )
      .join('')
  if (restore && all.length) await cached(1, true, all[0].id)
  $('#history').value = session?.id || ''
}
$('#history').onchange = (e) => {
  if (e.target.value) cached(1, true, Number(e.target.value)).catch((e) => toast(e.message))
}
bindForm('#query', async (data) => {
  if (searching) return
  searching = true
  const submit = $('.gold')
  submit.disabled = true
  $('#history').disabled = true
  $('#status').textContent = '正在通过本地主机检索…'
  try {
    for (const key of ['year_from', 'year_to']) data[key] = Number(data[key]) || null
    const result = await api('/api/search', data)
    showResults(result)
    await Promise.all([historyList(), monitor()])
  } catch (error) {
    $('#status').textContent = '检索未完成，请检查连接与检索条件。'
    throw error
  } finally {
    searching = false
    submit.disabled = false
    $('#history').disabled = false
  }
})
$('#query [name=sort]').onchange = () => {
  if ($('#query [name=keyword]').value.trim()) $('#query').requestSubmit()
}

const badge = (text) =>
  `<span class="badge ${/失败|权限|登录|验证|异常|重试|不完整|未找到|未收到/.test(text) ? 'warn' : ''}">${esc(text)}</span>`
function card(p, reading) {
  const id = p.id
  const file = p.filename
    ? `${button('read', '阅读与笔记', id, 'primary')} ${button('download', '下载到此设备', id)}`
    : button('retry', '获取全文', id, 'primary')
  return `<article class="panel record"><h2>${p.favorite ? '★ ' : ''}${esc(p.title)}</h2>
    <div class="meta">${[p.authors, p.journal, p.year, p.tags].filter(Boolean).map(esc).join(' · ')}
      · <a href="${esc(p.url)}" target="_blank" rel="noopener noreferrer">本机打开知网 ↗</a></div>
    ${reading && p.memo ? `<p>${esc(p.memo)}</p>` : ''}
    <div class="row">${badge(p.nec_status)} ${badge(p.icloud_status)}
    ${p.duplicate ? badge('已有相同文件') : ''}
    ${p.filename ? badge(p.filename.endsWith('.pdf') ? 'PDF · 第 ' + p.progress + ' 页' : 'CAJ') : ''}
    <span class="push"></span>
    ${reading ? button('memo', '备注', id) + button('remove', '移出清单', id) : button('star', p.favorite ? '取消收藏' : '收藏', id)}
    ${p.filename && $('#settings [name=icloud_enabled]').checked ? button('retry', '交给外部同步目录', id) : ''}
    ${file}</div></article>`
}
async function records() {
  const reading = view === 'reading'
  if (!reading && view !== 'library') return
  const filters = new URLSearchParams(fields('#filter'))
  const rows = await api(reading ? '/api/reading' : '/api/library?' + filters)
  const target = $(reading ? '#list' : '#papers')
  if (!reading) $('#count').textContent = rows.length + ' 篇文献'
  const html =
    rows.map((p) => card(p, reading)).join('') ||
    `<div class="panel welcome">${reading ? '在检索结果中加入待读，或粘贴知网链接。' : '没有匹配的文献。获取全文后，文件会出现在这里。'}</div>`
  if (target._html !== html) {
    target.innerHTML = html
    target._html = html
  }
}
bindForm('#paste', async (data) => {
  await api('/api/reading', data)
  $('#paste').reset()
  await records()
})
bindForm('#filter', records)
$('#filter').oninput = () => records().catch((e) => toast(e.message))

async function download(id) {
  const response = await request(url(id) + '/file?download=true')
  if (!response.ok) throw new Error('文件下载失败')
  const disposition = response.headers.get('Content-Disposition') || ''
  const encoded = disposition.match(/filename\*=utf-8''([^;]+)/i)
  const link = document.createElement('a')
  link.download = encoded
    ? decodeURIComponent(encoded[1])
    : disposition.match(/filename="([^"]+)"/)?.[1] || 'CNKI'
  link.href = URL.createObjectURL(await response.blob())
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 30000)
}

async function render() {
  const generation = ++renderId
  const number = paper.progress
  $('#progress').value = number
  const viewer = $('#viewer')
  viewer.replaceChildren()
  $('#tools').hidden = !paper.filename.endsWith('.pdf')
  if ($('#tools').hidden) {
    $('#hint').textContent = 'CAJ 请下载原文件后使用 CAJViewer。'
    viewer.innerHTML = button('download', '下载到此设备', paper.id)
    return
  }
  if (!preview) {
    const response = await request(url(paper.id) + '/file')
    if (!response.ok) throw new Error('文件预览失败')
    const blob = await response.blob()
    if (generation !== renderId) return
    preview = URL.createObjectURL(blob)
  }
  $('#hint').textContent = '浏览器内置阅读器 · 请用上方页码记录进度。'
  viewer.innerHTML = `<iframe title="PDF 阅读器" src="${preview}#page=${number}"></iframe>`
}
async function openPaper(id) {
  paper = await api(url(id))
  if (preview) URL.revokeObjectURL(preview)
  preview = null
  $('#empty').hidden = true
  $('#open').hidden = $('#annotations').hidden = false
  $('#title').textContent = paper.title
  $('#pick').value = id
  fill('#annotations', paper)
  await render()
}
async function progress(n) {
  n = Math.max(1, Math.min(100000, Math.round(n) || 1))
  paper = await record(paper.id, { progress: n })
  await render()
}
$('#progress').onchange = (e) => progress(Number(e.target.value)).catch((e) => toast(e.message))
$('#pick').onchange = (e) => {
  if (e.target.value) openPaper(e.target.value).catch((e) => toast(e.message))
}
bindForm('#annotations', async (data) => {
  paper = await record(paper.id, { ...data, favorite: !!data.favorite })
  $('#title').textContent = paper.title
  $('#pick').selectedOptions[0].textContent = paper.title
  toast('笔记与题录已保存')
})
bindForm('#settings', async (data) => {
  data.icloud_enabled = !!data.icloud_enabled
  const unchanged = savedSettings.icloud_enabled === data.icloud_enabled &&
    savedSettings.icloud_path === data.icloud_path
  savedSettings = await api('/api/settings', unchanged ? { prefetch: data.prefetch } : data, 'PUT')
  fill('#settings', savedSettings)
  toast('设置已保存')
})

async function act(action, id) {
  switch (action) {
    case 'pause':
    case 'resume':
    case 'more':
      await api(`/api/sessions/${session.id}/${action}`, {})
      return cached()
    case 'page':
      return cached(id)
    case 'save':
    case 'fetch':
      await api(action === 'save' ? '/api/reading' : '/api/download', { item_id: id })
      toast(action === 'save' ? '已加入待读清单' : '已提交至本地主机，可在待读清单查看进度')
      return cached()
    case 'retry':
      await api(url(id) + '/download', {})
      toast('已提交至本地主机')
      break
    case 'memo': {
      const p = await api(url(id))
      const memo = prompt('待读备注', p.memo)
      if (memo !== null) await record(id, { memo })
      break
    }
    case 'remove':
      await record(id, { reading: false })
      break
    case 'star':
      await record(id, { favorite: !(await api(url(id))).favorite })
      break
    case 'read':
      await openPaper(id)
      location.hash = 'reader'
      return
    case 'next':
      return progress(paper.progress + 1)
    case 'prev':
      return progress(paper.progress - 1)
    case 'download':
      return download(id)
    case 'manual':
    case 'recover':
      await api('/api/browser/' + (action === 'manual' ? 'manual' : 'resume'), {})
      await monitor()
      await cached()
      break
  }
  await records()
}

document.addEventListener('click', async (e) => {
  const b = e.target.closest('button')
  if (!b) return
  if (b.dataset.key) {
    $('#query [name=keyword]').value = b.dataset.key
    $('#query').requestSubmit()
  }
  if (!b.dataset.act) return
  b.disabled = true
  try {
    await act(b.dataset.act, Number(b.dataset.id))
  } catch (error) {
    toast(error.message)
  } finally {
    b.disabled = false
  }
})

async function navigate() {
  view = location.hash.slice(1)
  if (!['search', 'library', 'reading', 'reader'].includes(view)) view = 'search'
  document.querySelectorAll('section').forEach((s) => (s.hidden = s.id !== view))
  document
    .querySelectorAll('nav a')
    .forEach((a) => a.classList.toggle('active', a.hash === '#' + view))
  if (view === 'reader') {
    const papers = await api('/api/library')
    $('#pick').innerHTML =
      '<option value="">选择文献</option>' +
      papers.map((p) => `<option value="${p.id}">${esc(p.title)}</option>`).join('')
    $('#pick').value = paper?.id || ''
  }
  if (view === 'search') await cached()
  await records()
}
window.onhashchange = () => navigate().catch((e) => toast(e.message))

async function start() {
  savedSettings = await api('/api/settings')
  fill('#settings', savedSettings)
  $('#engine').textContent =
    savedSettings.engine === 'mock' ? '模拟引擎 · 本地样本' : '真实引擎 · Playwright'
  await monitor()
  await navigate()
  await historyList(true)
}
async function tick() {
  try {
    await monitor()
    if (!document.hidden) {
      if (view === 'search' && session && !searching) await cached()
      await records()
    }
  } catch {
    $('#health').textContent = '连接中断，重试中'
  } finally {
    setTimeout(tick, health?.busy ? 850 : 3000)
  }
}
start()
  .then(() => setTimeout(tick, 1200))
  .catch((e) => toast(e.message))
