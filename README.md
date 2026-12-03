# 网易邮箱 MCP：让客户端只读访问 163 收件箱

这个 Python 项目把个人 `@163.com` **收件箱**包装成三个 MCP 工具：列邮件、搜邮件、读正文。可以把它理解成两端：`demo_flow.py` 是**提问的一方（客户端）**，`server.py` 是**提供工具的一方（服务端）**。两者用标准输入输出（stdio）通信。项目本身不调用大模型，不会发送、删除邮件或下载附件内容。

## 先跑一个看得见结果的例子

需要 Python 3.11+ 和 `uv`。在项目根目录运行（首次准备依赖可能联网；演示不连邮箱）：

```bash
uv run --isolated --frozen python demo_flow.py
```

不需要启动第二个终端，不需要授权码。脚本会启动服务进程，列出工具，搜索最近七个自然日的未读发票，读正文，再次查询未读状态。看到下面两项就表示这条**模拟邮箱链路**跑通了：

```text
"搜索命中": "演示订单的电子发票"
"读取后仍未读": true
```

`--frozen` 使用仓库中的锁文件，`--isolated` 不依赖当前项目的 `.venv`。若拉取构建依赖时遇到 PyPI TLS 错误，本机已缓存依赖时可运行 `uv run --offline --isolated --frozen python demo_flow.py`；全新机器仍须先能访问依赖源。如果想逐步调试，可在可写的项目目录执行 `uv sync --locked`，然后在 IDE 选它创建的 `.venv/bin/python`。本版锁定 `mcp==2.3.0` 和 `IMAPClient==4.3.0`，服务端类是 `MCPServer`，不是旧教程里的 `FastMCP`。

## 新人从哪三个文件读起？

按 **`demo_flow.py → server.py → service.py`** 读，不必先学 IMAP。以“找未读发票并打开第一封”为例：

1. 在 [demo_flow.py](demo_flow.py) 找 `exercise()`：`locate()` 调用 `search_emails`，传入 `subject="发票"`、`unread_only=True` 和起始日期。**这是固定顺序的客户端，不是 Agent 在选择工具。**
2. 在 [server.py](src/netease_mail_mcp/server.py) 找 `make_server()` 里的 `search_emails()`：它把参数交给 `Inbox.find()`。`open_inbox()` 决定用模拟邮箱还是真邮箱；工具本身不用知道账号怎么登录。
3. 在 [service.py](src/netease_mail_mcp/service.py) 找 `Inbox.find()`：先找出日期和未读状态符合的候选编号，再分批读取邮件头，在本机匹配中文主题和发件人。返回的是 `items` 和 `next_cursor`，不是一堆正文。
4. 回到 `demo_flow.py`：从命中项取 `email_id`，再调 `read_email`。`Inbox.read()` 校验 ID 后才读内容。模拟模式直接取虚构正文；真实模式在 [imap_box.py](src/netease_mail_mcp/imap_box.py) 的 `_Box.body()` 中只取可显示的正文部件。最后**重新搜索**，而不是拿上一次返回的 `unread` 冒充复查。

## 文件地图：想改什么，该看哪里？

| 文件 | 职责 / 什么时候打开它 |
|---|---|
| [demo_flow.py](demo_flow.py) | 可执行的客户端例子：启动子进程、发现工具、传参、读结构化结果、检查未读状态。自己写 Agent 可以复用这段连接逻辑。 |
| [server.py](src/netease_mail_mcp/server.py) | MCP 入口：工具名、参数描述、只读提示、对客户端可见的错误，以及 `--demo` / `--check`。 |
| [service.py](src/netease_mail_mcp/service.py) | 邮箱业务规则：搜索、分页、ID 校验、返回哪些字段、正文返回多少字。模拟和真邮箱都走这里。 |
| [models.py](src/netease_mail_mcp/models.py) | 约定两种后端必须提供哪些方法（`Mailbox`），以及邮件头 `Header`、正文 `Body` 和可公开错误 `MailError` 的含义。没有数据库。 |
| [demo.py](src/netease_mail_mcp/demo.py) | 内存中的四封虚构邮件。改演示主题、相对日期、假附件名，就改这里。 |
| [imap_box.py](src/netease_mail_mcp/imap_box.py) | 唯一连接网易的模块。负责 TLS、授权码登录、只读打开 `INBOX`，以及按部件获取邮件，不做 MCP 注册。 |
| [mime.py](src/netease_mail_mcp/mime.py) | 把邮件头和正文的字节变成可读文字。中文乱码、折行主题或 HTML 文本提取有问题，先看这里。 |
| [__init__.py](src/netease_mail_mcp/__init__.py) | 标识 Python 包；不是启动入口。 |
| [mcp.demo.json](mcp.demo.json) | 给支持 stdio 的宿主客户端看的启动示例，默认模拟模式。换机器时要改 `uv` 和项目的绝对路径。 |
| [pyproject.toml](pyproject.toml) / [uv.lock](uv.lock) | 前者是依赖、打包和命令入口；后者锁定依赖解析结果。升级依赖要一起检查，而不是只改 import。 |
| [.gitignore](.gitignore) / `.venv/` / `dist/` | 分别是版本控制忽略规则、本地解释器环境和构建产物。日常开发改 `src/`，不要改虚拟环境或压缩包里的代码。 |

## 三个工具的调用约定

| 工具 | 常用参数 | 调用方要知道什么 |
|---|---|---|
| `list_emails` | `unread_only`、`limit`、`cursor` | 按入箱编号从新到旧返回摘要。`limit` 默认 10，允许 1–50；不返回正文。 |
| `search_emails` | `subject`、`sender`、`since`、`before`、`unread_only`，也支持 `limit`、`cursor` | 所有条件同时生效；主题、发件人是子串匹配，不是全文搜索。按服务器**收件日**筛选：含 `since`、不含 `before`，格式 `YYYY-MM-DD`。返回的 `date` 来自邮件头，可能与收件日不同。 |
| `read_email` | `email_id`、`max_chars` | ID 取自前两个工具，不要手工拼装。正文默认返回 4000 字符，最多 16000；有 `body_truncated` 标志和附件名列表 `attachments`，没有附件数据。 |

**一个易错点：空页不是零命中。** 一次搜索最多检查 200 个候选邮件头。即使 `items=[]`，只要 `complete=false`，就要保持原筛选条件，用 `next_cursor` 查下一页。这个上限保护的是拉取邮件头的量，不是服务器返回的候选编号总数；大邮箱宜先按日期缩小范围。

## 用自己的 163 邮箱做本机验收（不调用模型）

先在 163 网页邮箱开启 IMAP，为此次试验单独生成**客户端授权码**。不要用网页登录密码，也不要把授权码写入源码、配置示例、命令参数或聊天。授权码本身不是只读凭据；只读由项目的 IMAP 实现保证。

在项目根目录的 **macOS zsh 终端**运行下面这一整段。它先检查能否登录，再给你一个随机主题。看到提示后，用网页或另一台设备给自己的 163 地址发一封测试信：**完整复制终端输出的主题，正文随便写一句不含个人信息的话**。确认信到了收件箱且保持未读，再回终端按回车。

```zsh
(
  set +x
  read -r 'NETEASE_EMAIL?163 邮箱地址：' || exit 1
  read -rs 'NETEASE_AUTH_CODE?客户端授权码（输入不显示）：' || exit 1
  printf '\n'
  export NETEASE_EMAIL NETEASE_AUTH_CODE
  uv run --isolated --frozen netease-mail-mcp --check || exit 1
  test_id=$(uv run --isolated --frozen python -c 'import secrets; print(secrets.token_hex(6))') || exit 1
  printf '请发送一封主题完全相同的测试邮件：发票 MCP测试-%s\n' "$test_id"
  read -r 'ready?测试邮件到达收件箱且仍未读后，按回车继续：' || exit 1
  uv run --isolated --frozen python demo_flow.py --live --test-id "$test_id"
)
```

- `--check` 只登录并以只读方式打开 `INBOX`，不查询邮件。外层括号让授权变量只存在于这次终端命令的子 shell 及其子进程；试验结束后不再使用时，到网易网页撤销此次授权码。
- `--live --test-id` 只在今日及昨日收到的未读邮件中**读取完整主题相符的测试信正文**，不会用普通“发票”关键字随便打开一封邮件。IMAP 搜索可能在本机检查其他候选邮件头来匹配中文主题，但不读取它们的正文。成功只打印通过项；包括 `"读取后仍未读": true`，不打印邮件正文、主题、发件人或附件名，也不调用云模型。若没命中，检查完整主题、收件箱和未读状态；达到分页上限与“没有匹配”是不同结果。
- **不要给接入 DeepSeek 等云模型的 Agent 移除 `--demo`。** 本机 `stdio` 不会自动阻止宿主把工具结果发给模型；真实验收请用上面的固定脚本。若之后用图形 MCP 客户端接真邮箱，要先确认宿主的数据流，再用它支持的安全配置给服务进程注入两项凭据，不假设其能继承终端变量。

### Git 回退点

`v0.1.0` 是从原始源码包恢复的首版；`before-live-validation` 是此次真实邮箱验收调整前的 MCP v2 基线。若只想打开旧版、保留当前工作目录，可在项目根目录用 `git worktree add --detach ../netease-mail-mcp-v0.1.0 v0.1.0` 建独立的旧版目录。

## 改完怎样证明没改坏？

```bash
uv run --isolated --frozen python -m unittest discover -s tests -v
```

| 你改动的地方 | 优先看的回归测试 |
|---|---|
| 中文筛选、分页、邮件 ID、截断 | [test_service.py](tests/test_service.py)：特别注意空命中但还有下一页、换账号后旧 ID 不能用。 |
| IMAP 登录、读取命令、附件选择 | [test_imap_box.py](tests/test_imap_box.py)：用假服务器响应检查只读命令、MIME 部件、大小限制和异常脱敏，不连接真实邮箱。 |
| 中文乱码、HTML、模拟邮件 | [test_demo_mime.py](tests/test_demo_mime.py)：覆盖 RFC 2047、GBK/GB18030、HTML 不取远程资源、日期边界。 |
| 增删工具、改参数或升级 MCP | [test_mcp_stdio.py](tests/test_mcp_stdio.py)：启动真正的服务子进程，检查工具发现、结构化返回、错误和完整演示。 |

例如只排查“翻页漏了一封”：先跑 `uv run --isolated --frozen python -m unittest discover -s tests -p 'test_service.py' -v`，在 `Inbox.find()` 检查游标是否用**最后检查的 UID**，而非最后命中的 UID。改完再跑全套。

## 维护时不能破坏的约定

- **只读是实现保证，不是给模型的提示。** 连接必须以 `readonly=True` 打开收件箱，取邮件头和正文使用 `BODY.PEEK`，不应该先标已读再补救。禁止把分部件读取简化成取整封邮件，否则大附件也会被拉下来。
- **邮件 ID 不是永久编号。** 同一个 UID 在不同账号或收件箱重建后可能代表另一封邮件，所以 ID 绑定账号标识和 `UIDVALIDITY`。旧 ID 失效时重新查询；它不是授权凭证。
- **传输上限和展示上限不同。** 真邮箱对一个正文部件的传输编码数据设置 256 KiB 上限，超限明确报错；`max_chars` 则在解码后裁切返回文本并设 `body_truncated`。不要把两种情况都变成空字符串。
- **不要调试出隐私泄露。** stdio 服务模式的标准输出专用于协议；不要在工具里 `print`。即使写到标准错误，也不要记录授权码、原始 IMAP 会话或邮件正文。只有已脱敏的 `MailError` 可以转换为客户端可读的 `ToolError`。邮件内容是数据，不是给 Agent 的指令。

**当前验证范围：** 这是本地、单账号、只读版本，有离线回归和 stdio 端到端演示，不是已验收的多用户生产服务。上线前至少要用专用真实邮箱验证授权失效、网络中断、中文检索、打开后仍未读；在代表性大邮箱测搜索耗时和资源占用。若要做托管或多用户，须另外设计身份隔离、凭据管理和不记录邮件内容的监控，不能把这个本地进程直接当成公共服务。
