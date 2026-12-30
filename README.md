# CNKI-Desk v1

在校园网内网主机上运行的单人文献工作台。可在本机或自己的远程客户端设备（如笔记本浏览器）检索、翻阅缓存、记笔记和取文件。登录或验证时需要操作主机桌面。无需 Node、模型服务或额外数据库。

## 合规与免责声明

**仅限本人使用合法获得的校园网或机构访问权限，开展个人学术学习与研究。禁止批量爬取、共享代理、商业使用及绕过任何技术措施。**

本项目与中国知网（CNKI）无隶属或合作关系，未经其背书。使用者须遵守知网服务条款和所在机构的图书馆规定，事先确认检索、预读、下载和个人同步存储均在授权范围内。仅获取本人有权下载的文献，遇到登录过期或验证码请暂停并人工处理，无下载权限时停止。使用者自行承担使用与数据保管责任。

## 五分钟试用

在项目根目录执行。需要 Python 3.10+，建议使用 3.11–3.13。模拟引擎无需校园网或浏览器安装。以下命令只监听本机。

**Linux**

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
CNKI_DESK_ENGINE=mock python -m app.run --host 127.0.0.1 --port 8765
```

**Windows PowerShell**

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:CNKI_DESK_ENGINE = "mock"
.\.venv\Scripts\python.exe -m app.run --host 127.0.0.1 --port 8765
```

打开 <http://127.0.0.1:8765>，右上角应显示「模拟模式」。检索「大学生就业」，查看第 1 页和随后缓存的第 2、3 页。加入待读、点击「获取全文」，再到「我的文献」下载或阅读三页示例 PDF。模拟题录、网址、样本文件均为测试数据，外部原文链接不指向相应真实论文。按 Ctrl+C 停止。

| 模拟关键词 | 预期行为 |
| --- | --- |
| 登录 | 第 1 页前显示「需要重新登录」 |
| 验证 | 第 2 页前显示「等待人工验证」，保留第 1 页 |
| 下载验证 | 获取全文时暂停 |
| 无权限 | 获取全文显示「当前文献无下载权限」，其他文献仍可处理 |
| 重复 | 模拟翻页失败，阻止重复入库 |
| 空结果 | 知网总数与缓存条数均为 0 |

模拟验证可直接点击「已处理，恢复任务」。真实模式下须先由本人处理。直接运行 `python -m app.run` 时，引擎由 `CNKI_DESK_ENGINE` 选择，默认 `real`。两个模式的会话、文献和设置在同一数据库中按模式隔离。

## 在校园网内网主机部署

1. 用本人的机构入口确认访问权限与订购范围。把项目放在独立的本地目录，如 `C:\CNKI-Desk`，避免项目、登录配置或数据库进入同步盘。
2. Windows 用户在项目目录打开 PowerShell，检查脚本后运行 `.\scripts\setup-windows.ps1`。如执行策略阻止运行且机构允许，可先用 `Set-ExecutionPolicy -Scope Process Bypass` 临时放行，仅对当前 PowerShell 进程生效。安装脚本创建或复用虚拟环境，安装依赖并试启动 Edge，必要时安装 Playwright Chromium。Linux 用户按上节安装依赖，再运行 `python -m playwright install chromium`。
3. 使用下表中的命令启动一个实例，保持交互桌面和命令窗口开启。请勿启用多进程或自动重载。

| 场景 | 项目根目录下的启动命令 |
| --- | --- |
| Windows 真实模式 | `.\scripts\start-windows.bat` |
| Windows 模拟模式 | `.\scripts\start-windows.bat --mock` |
| 已激活虚拟环境，显式指定本机监听 | `python -m app.run --host 127.0.0.1 --port 8765` |

Windows 批处理每次默认使用真实引擎，忽略继承的 `CNKI_DESK_ENGINE` 并提示，只有本次传入 `--mock` 才使用模拟引擎。受支持的入口为该脚本和 `python -m app.run`，默认监听 `127.0.0.1:8765`。脚本读取 `CNKI_DESK_HOST`，启动前检查环境变量。直接运行 Uvicorn 时应用也会检查常见监听参数，但无法推断任意嵌入式服务器的实际绑定地址。

在「阅读与设置」点击「在本地主机打开浏览器」，本人在专用窗口按学校要求登录并确认机构身份，再点「已处理，恢复任务」。后台关闭可见窗口并按需用同一配置目录无头启动。临时会话可能需要重新登录。请勿替换为日常浏览器配置。需要常驻时可用任务计划程序在交互用户登录后运行脚本。

### 可选远程访问

**服务使用 HTTP。仅在受保护的加密连接（如 Tailscale / WireGuard 私有组网）上远程使用。** 令牌持有者可以查看文献和笔记、操作任务及修改设置。先用防火墙仅放行本人客户端到 TCP 8765，检查宽泛的 Python 放行规则。请勿向整个校园网或公网开放，不要配置端口映射。无法限制访问时保持本机模式。

- `CNKI_DESK_HOST` 或 `--host` 指定监听地址。优先绑定主机的私有地址。仅在确需监听所有 IPv4 接口时显式设置 `CNKI_DESK_HOST=0.0.0.0` 或传入 `--host 0.0.0.0`。除 `127.0.0.1`、`localhost`、`::1` 外的绑定均要求非空 `CNKI_DESK_API_TOKEN`。
- `CNKI_DESK_ALLOWED_HOSTS` 填写浏览器访问的**服务端**局域网或私有网络 IP、主机名，逗号分隔，不含协议、端口或路径。默认只接受 localhost、127.0.0.1 和 [::1]，允许带端口。监听所有接口不会放宽 Host 校验，不支持通配符。
- 用密码管理器生成并保管长随机 ASCII 令牌。设置后本机和远程所有 `/api/*` 请求都需要 `Authorization: Bearer <token>`。网页提示输入，令牌仅在页面内存中保存，刷新或关闭页面即可清除。不要放入 URL、脚本、日志或版本库。

例如在新的 PowerShell 窗口中，将示例地址换成服务端实际私有 IP。停止后关闭窗口以清除该进程的环境变量。

```powershell
$env:CNKI_DESK_HOST = "100.100.10.20"
$env:CNKI_DESK_ALLOWED_HOSTS = "100.100.10.20"
$env:CNKI_DESK_API_TOKEN = (Get-Credential -UserName "desk" -Message "在密码栏输入访问令牌").GetNetworkCredential().Password
.\scripts\start-windows.bat
```

Linux 在已激活虚拟环境的 Bash 中可使用以下命令。

```bash
export CNKI_DESK_ALLOWED_HOSTS=100.100.10.20
read -rs -p 'Token: ' CNKI_DESK_API_TOKEN
export CNKI_DESK_API_TOKEN
python -m app.run --host 100.100.10.20 --port 8765
unset CNKI_DESK_API_TOKEN CNKI_DESK_ALLOWED_HOSTS
```

在自己的客户端打开 `http://100.100.10.20:8765`（替换为实际地址）。403 时检查 Host 名单和写请求的同源限制，401 时核对令牌。更改环境变量后重启服务。

## 使用方法

- **检索与缓存**　选择主题、篇名、关键词、作者或学术期刊，可指定年份和排序。切换排序会发起新检索。检索历史可恢复原条件和缓存。状态栏区分知网报告的总数、缓存条数和预读进度。「本轮预读完成」后仍可加载更多。预读设为 0 时只自动读首页，加载更多每次取一页。暂停保留已提交的页，正在访问的页面可能稍后才结束。
- **待读清单**　保存题录或粘贴 http(s) 的 cnki.net 文献详情链接，支持备注。获取全文由主机执行，直接点原文链接则由当前浏览器打开。移出待读不会删除已保存的原文件。直接从结果获取的任务也可在待读查看。
- **我的文献**　用题名、作者、期刊、年份、标签和收藏筛选。点「下载到此设备」由当前浏览器保存文件。相同内容共用一份本地原件，不同来源记录保留各自笔记。原件按 SHA-256 命名，下载和交付时使用题名与短指纹。
- **阅读与设置**　默认用浏览器内置 PDF 阅读器。用上方页码或上一页、下一页记录阅读位置，内置阅读器内部的滚动不会回传页码。预览与下载均通过同源请求获取文件，不加载第三方脚本。修改题名、作者、期刊、标签、收藏或笔记后点保存。CAJ 保留原件，下载后用 CAJViewer 打开。

### 可选本地同步目录

按机构规定选择本人控制的专用目录（如 iCloud Drive、OneDrive 或网盘同步目录），避免其他用户修改该目录及其链接。先在主机上创建目录，启动前设置本机绝对路径，例如 PowerShell 中执行 `$env:CNKI_DESK_SYNC_ROOT = "D:\Papers"`。在网页设置中填写根目录本身或已创建的子目录并启用自动交付。未配置根目录时无法启用。不支持 UNC 路径或指向范围外的符号链接。可随时取消勾选并清空路径。

「已保存到本地」表示主机归档完成。「已交给外部同步目录」表示已复制并校验内容，后续上传和客户端同步需自行确认。目录不存在、冲突或不可写时会独立显示交付失败。修复后点「交给外部同步目录」重试，无需再次下载。数据库、登录配置和笔记留在主机。

## 内部结构

```text
客户端浏览器 ── LAN / Tailscale ── FastAPI + 静态网页
                                  ├─ SQLite 题录、缓存、阅读记录、设置
                                  └─ 单个 FIFO 队列
                                       ├─ RealCNKIEngine → Edge / Chromium → 知网
                                       └─ MockCNKIEngine → 模拟题录与 PDF
下载事件 → inbox → 文件检查与去重 → originals → 网页取回 / 可选同步目录
```

| 位置 | 用途 |
| --- | --- |
| app/main.py、web/ | HTTP 接口及无需构建的 HTML、CSS、JS |
| app/worker.py、app/store.py | 单队列、暂停恢复、SQLite 事务与检索历史 |
| app/domain.py、app/selectors.py、app/real.py | 访问状态、知网 DOM 配置、真实浏览器 |
| app/mock.py、app/files.py | 本地模拟、文件校验与交付 |
| data/library.db、data/browser-profile/ | 数据库及登录状态，按需创建，勿上传或共享 |
| files/inbox/、files/originals/ | 下载暂存及保留原件 |

一次检索记录编号、UTC 时间、关键词、范围、年份、排序、总数、预读目标和状态。首个任务完成即返回首页，每次预读只排一页，后续任务按队列顺序执行。缓存翻页只读 SQLite。重新接续不同会话时可能需逐页重放原查询。检查页码、首行身份、上次缓存顺序、总数及重复键后才提交。作者等字段以列表可见信息为准，手动链接在获取时尽量从详情补全。任务队列保存在内存中，重启后中断的预读可继续，下载需手动重试。

下载使用 Playwright 的 `expect_download`、完成状态及 `save_as`。检查最小大小、PDF 头尾或已识别的 CAJ 系列文件头，再按内容指纹归档。检查不能证明所有页面或专用格式内部结构均完好。不会自动导入任意放进 inbox 的文件。备份时先关闭服务，把数据库和 originals 一同备份到另一块受保护的盘；浏览器配置含敏感登录信息，请单独保护。脚本默认关闭 HTTP 访问日志。

### 接口与测试

交互式文档已关闭。仅未配置令牌时提供 `/openapi.json`。下列示例在未配置令牌的本机模拟模式下执行，编号用响应中的实际值替换。

```bash
curl http://127.0.0.1:8765/api/health
curl -H 'Content-Type: application/json' -d '{"keyword":"大学生就业"}' http://127.0.0.1:8765/api/search
curl 'http://127.0.0.1:8765/api/sessions/1?page=2'
curl -H 'Content-Type: application/json' -d '{"item_id":1}' http://127.0.0.1:8765/api/download
curl http://127.0.0.1:8765/api/papers/1
curl -f 'http://127.0.0.1:8765/api/papers/1/file?download=true' -o sample.pdf
```

在虚拟环境中运行 `python -m pytest -q`。要同时执行知网页面夹具与交互界面浏览器测试，先执行 `python -m playwright install chromium`。未安装该浏览器时会跳过这些浏览器测试。测试使用临时数据库和拦截的页面，不需要知网账户。

## 故障处理

| 提示或现象 | 建议 |
| --- | --- |
| 需要重新登录 / 等待人工验证 | 队列暂停。远程进入主机，打开专用浏览器完成登录或验证，再点恢复。若仍被拦截，停止尝试并人工检查学校入口。 |
| 当前文献无下载权限 | 本篇停止，核对机构订购范围。只有在线阅读权限时使用官方页面。 |
| 初始页面无结果、翻页校验超时或重复 | 核对实际总数、范围、排序和 DOM。可先将预读设为 0。结果集变化时发起新检索。 |
| 未找到年份控件 | 先清空年份检索，检查 app/selectors.py 的 START、END、APPLY。不会用本地过滤冒充知网全库筛选。 |
| 未收到完整下载或格式异常 | 检查链接是否过期，是否打开了在线阅读页、新标签页、登录页或专用下载器。重新检索后选择有效链接。 |
| 浏览器打不开 | 确认交互用户已登录，只有一个服务在使用配置目录。运行安装脚本；若 Edge 后来不可用，手动安装 Playwright Chromium。 |
| 远程客户端连不上 | 依次检查主机本地 health、启动监听地址、Windows 防火墙、Tailscale 访问控制与校园网设备隔离。 |

## 部署后验收清单

- [ ] 核实学校政策与访问入口，确认专用浏览器的机构身份、重启持久性及校网重连。
- [ ] 对照首页字段、学术期刊选项、起止年份、排序标识、真实总数、作者、刊源和题名链接。优先调整 `app/selectors.py`。年份控件及不同机构页面尤其需要现场确认。
- [ ] 逐页核对第 1–3 页的首尾条目、原始排名和末页。测试暂停、切换历史、继续及重新排序。确认已有缓存翻页不触发知网访问。
- [ ] 各选一篇有权限的 PDF 和 CAJ，确认下载事件、文件头、大小、原件打开、重复下载、网页取回和客户端阅读。对照无权限或仅在线阅读页面的实际提示。
- [ ] 验证登录过期、安全验证、人工恢复和重启后重试。不会自动解验证码、导入他人凭据或规避权限检查。
- [ ] 测试断网、磁盘不可写、外部目录交付及客户端实际同步。核对防火墙，确保其他设备无法访问。

## 参考与许可

本项目采用 [MIT 许可证](LICENSE)。

[cnki-mcp-server](https://github.com/xxxxchaos/cnki-mcp-server)（MIT）提供检索、详情选择器和浏览器复用思路，其配置标注验证日期为 2025-05-25。[cnki-research-helper](https://github.com/chonpszhou/cnki-research-helper)（MIT）记录了 2026-05-14 的列表提取方式，并提供分页、验证提示和 PDF 检查参考。完整版权和许可声明见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。本项目使用正常中文浏览器环境、会话复用和顺序等待；不提供开放 CDP 代理、验证码解答或独立绕过登录的下载通道。
