# Mail163 Community：兼容网易 163 邮箱的 MCP（非官方社区版）

> 非官方开源项目，与网易公司无关联；“网易”“163”仅用于说明兼容性，相关商标归其权利人所有。

这个 Python 项目把个人 `@163.com` **整个邮箱**（收件箱、已发送、草稿箱、已删除、自定义文件夹）包装成 MCP 工具：读、搜、读正文、列文件夹、统计、附件列表/下载、等新邮件；设置 `NETEASE_MAIL_MODE=send` 后增加发送、回复、转发、存草稿（可选本地附件，只限 `NETEASE_OUTBOX_DIR` 目录）；设置 `full` 后再增加标记已读/未读、移动、删除到垃圾箱、新建文件夹。所有发送/删除都必须先预览、再 `confirm=true`。可以把它理解成两端：`demo_flow.py` 是**提问的一方（客户端）**，`server.py` 是**提供工具的一方（服务端）**。两者用标准输入输出（stdio）通信。项目本身不调用大模型。

## 发布到魔搭 MCP 广场（STDIO 托管）

魔搭的 STDIO 托管会用 `uvx` 从 PyPI 安装并启动服务，再给用户一个 SSE 连接地址；用户不需要本地装 Python。仓库里的 [mcp.modelscope.json](mcp.modelscope.json) 是可直接粘贴的服务配置：

## 服务配置

```json
{
  "mcpServers": {
    "mail163-community": {
      "command": "uvx",
      "args": ["mail163-community"],
      "env": {
        "NETEASE_EMAIL": "your-account@163.com",
        "NETEASE_AUTH_CODE": "your-client-auth-code",
        "NETEASE_MAIL_MODE": "send",
        "NETEASE_ALLOW_ATTACHMENTS": "1"
      }
    }
  }
}
```

- `command` 必须是 `uvx`，`args` 只放包名；不能写本地绝对路径，也不能有注释。
- 发布前必须先把 `mail163-community` 发到 PyPI；`uvx` 的命令名和包名必须一致。
- `env` 是用户连接时填写的字段，不要把真实授权码写进 README 或 JSON。
- 部署检测只调用 `list_tools`；本服务无凭据也能启动并列出工具，检测可以通过，但**检测通过不代表能连 163**，上架后必须手动测搜索/读信。
- 公开服务建议先用 `NETEASE_MAIL_MODE=send`；需要整理功能时再把该值改为 `full`，`full` 会额外暴露标记/移动/删除，删除仍需 `confirm=true`。附件下载默认单附件 1 MiB；附件发送默认关闭，配置 `NETEASE_OUTBOX_DIR` 后才可用。

发布步骤：

1. `rm -rf dist && uv build`，再用 `UV_PUBLISH_TOKEN=... uv publish` 发布到 PyPI；不要把 token 贴到聊天或仓库。
2. 如果是 GitHub 快速创建，仓库根目录 README 必须包含上面的 `mcpServers` 配置；否则用魔搭“自定义创建”直接粘贴。
3. 创建页填写：英文名 `mail163-community`、展示名“Mail163 Community（网易 163 邮箱 MCP，非官方）”、分类 `communication`、图标 [assets/icon-512.png](assets/icon-512.png)、托管类型“可托管部署”。
4. 等待部署检测通过，在“连接”页填入自己的地址和授权码，再用“工具测试”验证 `list_emails` / `search_emails` / `read_email`。

### 发新版本：先 PyPI，再魔搭

魔搭托管的就是 `uvx mail163-community`，包从 PyPI 拉；**顺序不能反**——只改魔搭不发 PyPI，用户跑的还是旧代码。版本号是唯一契约，同一个号不能覆盖上传。

1. 改 [pyproject.toml](pyproject.toml) 的 `version`（例如 `0.3.0` → `0.4.0`）。
2. 跑离线回归：`uv run --isolated --frozen python -m unittest discover -s tests -v`。
3. 构建：`rm -rf dist && uv build && ls dist/`，应出现新的 `mail163_community-0.4.0-py3-none-any.whl` 和 `.tar.gz`。
4. 上传：`uv publish --token pypi-...`，或先 `export UV_PUBLISH_TOKEN=pypi-...` 再 `uv publish`。token 只出现在你自己的终端里，不要写进仓库、shell 历史或聊天。
5. 验证安装：`uvx mail163-community@0.4.0 --check`。用精确版本号而不是 `@latest`，本地 `uvx` 有缓存，`@latest` 可能还是旧的；`--check` 会顺带打印附件下载/发送的开关状态。
6. 回魔搭把这条服务**重新部署**一次：托管实例是部署时才 `uvx` 拉包的，不重新部署就一直跑旧版本。等服务管理页的部署检测通过，再用「工具测试」确认 `send_email` 的入参里出现了 `attachments`。
7. PyPI 页面上的说明文字直接来自 `README.md`，构建时重新打包，发布后过一眼。

> 魔搭托管实例里没有用户自己的文件，`NETEASE_OUTBOX_DIR` 在那里基本用不上：**附件发送只在本地源码或本地 `uvx` 方式下有意义**，服务说明里要写清楚，别让用户在托管版上找附件功能。

## 先跑一个看得见结果的例子

需要 Python 3.11+ 和 `uv`。在项目根目录运行（首次准备依赖可能联网；演示不连邮箱）：

```bash
uv run --isolated --frozen python demo_flow.py
```

不需要启动第二个终端，不需要授权码。脚本会启动服务进程，覆盖 16 个工具：文件夹读取、统计、附件列表/下载、回复/转发预览、真草稿、标记、移动、删除预览和发送预览/确认。看到下面两项就表示这条**模拟邮箱链路**跑通了：

```text
"搜索命中": "演示订单的电子发票"
"读取后仍未读": true
```

演示里的发送、回复、转发、草稿和写操作都走内存模拟，不会联网；真实发送需要 `NETEASE_MAIL_MODE=send`（或 `full`）和 `confirm=true`。

`--frozen` 使用仓库中的锁文件，`--isolated` 不依赖当前项目的 `.venv`。若拉取构建依赖时遇到 PyPI TLS 错误，本机已缓存依赖时可运行 `uv run --offline --isolated --frozen python demo_flow.py`；全新机器仍须先能访问依赖源。如果想逐步调试，可在可写的项目目录执行 `uv sync --locked`，然后在 IDE 选它创建的 `.venv/bin/python`。本版锁定 `mcp==2.3.0` 和 `IMAPClient==4.3.0`，服务端类是 `MCPServer`，不是旧教程里的 `FastMCP`。

## 新人从哪几个文件读起？

按 **`demo_flow.py → server.py → service.py`** 读，不必先学 IMAP。以“找未读发票并打开第一封”为例：

1. 在 [demo_flow.py](demo_flow.py) 找 `exercise()`：`locate()` 调用 `search_emails`，传入 `subject="发票"`、`unread_only=True` 和起始日期。**这是固定顺序的客户端，不是 Agent 在选择工具。**
2. 在 [server.py](src/netease_mail_mcp/server.py) 找 `make_server()` 里的 `search_emails()`：它把参数交给 `Inbox.find()`。`open_inbox()` 决定用模拟邮箱还是真邮箱；工具本身不用知道账号怎么登录。
3. 在 [service.py](src/netease_mail_mcp/service.py) 找 `Inbox.find()`：先找出日期和未读状态符合的候选编号，再分批读取邮件头，在本机匹配中文主题和发件人。返回的是 `items` 和 `next_cursor`，不是一堆正文。
4. 回到 `demo_flow.py`：从命中项取 `email_id`，再调 `read_email`。`Inbox.read()` 校验 ID 后才读内容。模拟模式直接取虚构正文；真实模式在 [imap_box.py](src/netease_mail_mcp/imap_box.py) 的 `_Box.body()` 中只取可显示的正文部件。最后**重新搜索**，而不是拿上一次返回的 `unread` 冒充复查。
5. 发送、回复、转发、草稿走 [smtp_sender.py](src/netease_mail_mcp/smtp_sender.py)：只有 `send`/`full` 模式才注册；`confirm=false` 只校验并返回预览，`confirm=true` 才连接 `smtp.163.com:465`。回复会带 `In-Reply-To`/`References`，草稿通过 IMAP `APPEND` 写入草稿箱。
6. 出站附件先在 [attachments.py](src/netease_mail_mcp/attachments.py) 校验：只读 `NETEASE_OUTBOX_DIR` 内的普通文件，越界、超数量或超大小直接报错，再把读好的字节交给 `smtp_sender` 拼 `multipart/mixed`。收信型的 Agent 不要用来信内容拼路径。
7. 附件下载走 `_Box.attachments()` / `_Box.attachment()`：先读 `BODYSTRUCTURE` 拿元数据，再按 section 取单个 MIME 部件；默认 1 MiB 上限，超过明确报错。
8. `full` 模式的标记/移动/删除走 IMAP `STORE` / `COPY` + `\Deleted` + `UID EXPUNGE`（网易不支持 MOVE）；删除只移到垃圾箱，不做永久删除。

## 文件地图：想改什么，该看哪里？

| 文件 | 职责 / 什么时候打开它 |
|---|---|
| [demo_flow.py](demo_flow.py) | 可执行的客户端例子：启动子进程、发现工具、传参、读结构化结果、检查未读状态。自己写 Agent 可以复用这段连接逻辑。 |
| [server.py](src/netease_mail_mcp/server.py) | MCP 入口：16 个工具、模式选择、只读/发送/写标注、文件夹 ID 解析、对客户端可见的错误，以及 `--demo` / `--check`。 |
| [service.py](src/netease_mail_mcp/service.py) | 邮箱业务规则：文件夹 token、搜索、分页、ID 校验、附件、统计、等待、标记/移动/删除/草稿。模拟和真邮箱都走这里。 |
| [models.py](src/netease_mail_mcp/models.py) | 约定两种后端必须提供哪些方法（`Mailbox`），以及邮件头 `Header`、正文 `Body` 和可公开错误 `MailError` 的含义。没有数据库。 |
| [demo.py](src/netease_mail_mcp/demo.py) | 内存中的五封虚构邮件（含一封已发送）。改演示主题、相对日期、假附件名，就改这里。 |
| [imap_box.py](src/netease_mail_mcp/imap_box.py) | 唯一连接网易 IMAP 的模块。负责 TLS、授权码登录、选文件夹、邮件头/正文/附件/统计，以及 full 模式的标记/移动/删除/建文件夹/草稿。 |
| [smtp_sender.py](src/netease_mail_mcp/smtp_sender.py) | 唯一连接网易 SMTP 的模块。参数校验、预览、`confirm=true` 发送、回复头、草稿消息构建；附件只接收已校验的字节，不碰文件系统。 |
| [attachments.py](src/netease_mail_mcp/attachments.py) | 出站附件入口：`NETEASE_OUTBOX_DIR` 目录禁锢、数量/大小上限、MIME 推断，把文件读成内存里的 `Outgoing`。 |
| [mime.py](src/netease_mail_mcp/mime.py) | 把邮件头和正文的字节变成可读文字。中文乱码、折行主题或 HTML 文本提取有问题，先看这里。 |
| [__init__.py](src/netease_mail_mcp/__init__.py) | 标识 Python 包；不是启动入口。 |
| [mcp.demo.json](mcp.demo.json) | 开发者本机的模拟模式启动示例；换机器时要改 `uv` 和项目路径。用户不需要。 |
| [check_live.sh](check_live.sh) | 开发者本机真实邮箱验收：登录检查、生成测试编号、等待发信、跑 stdio 全链路。 |
| [run_live_server.sh](run_live_server.sh) | **仅开发者本机调试**：读取 `.env.local` 后启动真实模式；不面向用户。 |
| [mcp.live.json](mcp.live.json) | **仅开发者本机调试**的宿主配置示例，只引用启动器，不含授权码。 |
| [mcp.modelscope.json](mcp.modelscope.json) | 魔搭 STDIO 托管配置模板：`uvx` + PyPI 包名 + 环境变量占位符，可直接粘贴到创建页。 |
| [assets/icon-512.png](assets/icon-512.png) | 512×512 服务图标，用于魔搭创建页。 |
| [LICENSE](LICENSE) | MIT 许可。 |
| [setup_local_env.sh](setup_local_env.sh) | 仅开发者本机：把凭据、`NETEASE_MAIL_MODE` 和附件开关以 600 权限写进 `.env.local`（已被忽略）；用户不需要。 |
| [.env.example](.env.example) | 变量名模板，只有占位符。真实值只写 `.env.local`，不要写这里。 |
| [pyproject.toml](pyproject.toml) / [uv.lock](uv.lock) | 前者是依赖、打包和命令入口；后者锁定依赖解析结果。升级依赖要一起检查，而不是只改 import。 |
| [.gitignore](.gitignore) / `.venv/` / `dist/` | 分别是版本控制忽略规则、本地解释器环境和构建产物。日常开发改 `src/`，不要改虚拟环境或压缩包里的代码。 |

## 工具的调用约定

| 工具 | 模式 | 常用参数 / 说明 |
|---|---|---|
| `list_emails` | readonly | `folder`（默认 INBOX）、`unread_only`、`limit`、`cursor`；不返回正文。 |
| `search_emails` | readonly | `folder`、`subject`、`sender`、`since`、`before`、`unread_only`、`limit`、`cursor`；主题/发件人子串匹配，按收件日筛选。 |
| `read_email` | readonly | `email_id`、`max_chars`（1–16000）；ID 自带文件夹和 UID；返回 To/Cc/Message-ID/References/Reply-To，附件只给文件名。 |
| `list_folders` | readonly | 无参数；返回文件夹名、flags、分隔符，中文名按 modified UTF-7 解码。 |
| `get_mailbox_stats` | readonly | `folder`（默认 INBOX）；返回 `messages`、`unseen`、`uidnext`、`uidvalidity`。 |
| `get_email_attachments` | readonly | `email_id`；返回文件名、类型、大小、`attachment_id`，不下载内容。 |
| `download_attachment` | readonly（需开关） | `email_id`、`attachment_id`、`max_bytes`（默认 1 MiB，最大 5 MiB）；返回 Base64，超限报错。 |
| `wait_for_message` | readonly | `folder`、`subject`、`sender`、`since`、`unread_only`、`timeout_seconds`（1–60）、`interval_seconds`、`limit`；只返回调用之后到达的匹配邮件。 |
| `send_email` | send / full | `to`、`subject`、`body`、`cc`、`bcc`、`html`、`confirm`、`attachments`；纯地址、逗号分隔；`attachments` 是 `NETEASE_OUTBOX_DIR` 内的文件路径，最多 5 个、单文件 5 MiB、共 10 MiB。 |
| `reply_email` | send / full | `email_id`、`body`、`reply_all`、`html`、`confirm`；自动带 `In-Reply-To`/`References` 和 `Re:` 主题。 |
| `forward_email` | send / full | `email_id`、`to`、`body`、`html`、`confirm`、`attachments`；转发正文并可选带本地附件，不带原邮件附件。 |
| `save_draft` | send / full | `to`、`subject`、`body`、`cc`、`bcc`、`html`、`attachments`；真正写入草稿箱，不发送。 |
| `mark_emails_read` | full | `email_ids`（1–100 个，同文件夹）、`read`；批量标已读/未读。 |
| `move_emails` | full | `email_ids`、`folder`；批量移动，目标不存在会报错。 |
| `delete_emails` | full | `email_ids`、`confirm`；只移到垃圾箱，不永久删除；`confirm=false` 返回预览。 |
| `create_folder` | full | `name`；新建文件夹。 |

**一次搜索最多检查 200 个候选邮件头。** 即使 `items=[]`，只要 `complete=false`，就要保持原筛选条件，用 `next_cursor` 查下一页。这个上限保护的是拉取邮件头的量，不是服务器返回的候选编号总数；大邮箱宜先按日期缩小范围。

### 三种模式与二次确认

| 模式 | 注册的工具 | 说明 |
|---|---|---|
| `readonly` | 7 个读取工具（+ 开启附件下载时 8 个） | 默认。IMAP 全部 `readonly=True`，不改变邮件状态。 |
| `send` | readonly + `send_email`、`reply_email`、`forward_email`、`save_draft` | 可以发信/回复/转发/存草稿，但仍不能标记、移动、删除。 |
| `full` | send + `mark_emails_read`、`move_emails`、`delete_emails`、`create_folder` | 完整邮箱整理能力；删除只进垃圾箱。 |

发送、回复、转发、删除都必须两步：

1. 首次调用 `confirm=false`，只做校验并返回预览；
2. 确认后用完全相同的参数加 `confirm=true` 再调用一次。

`save_draft`、`mark_emails_read`、`move_emails`、`create_folder` 不需要二次确认。附件下载需要 `NETEASE_ALLOW_ATTACHMENTS=1`，默认关闭；它是只读操作，但会把附件内容交给调用方。附件发送默认关闭：配置 `NETEASE_OUTBOX_DIR` 后才能带附件，且只读该目录内的文件。没有永久删除工具，也不支持转发时携带原邮件附件。

| 环境变量 | 默认 | 说明 |
|---|---|---|
| `NETEASE_MAIL_MODE` | `readonly` | `readonly` / `send` / `full`。 |
| `NETEASE_ALLOW_ATTACHMENTS` | `0` | `1` 才注册 `download_attachment`。 |
| `NETEASE_OUTBOX_DIR` | 无 | 配置后才允许发送附件；只读该目录内的普通文件，相对路径相对此目录解析，符号链接按解析后的真实路径判断。 |
| `NETEASE_EMAIL` | 无 | 完整的 `@163.com` 邮箱地址。 |
| `NETEASE_AUTH_CODE` | 无 | 客户端授权码，不是网页登录密码；IMAP 和 SMTP 共用。 |

## 开发者本机验收：用自己的 163 邮箱（不调用模型）

先在 163 网页邮箱开启 IMAP，为此次试验单独生成**客户端授权码**。不要用网页登录密码，也不要把授权码写入源码、配置示例、命令参数或聊天。授权码本身不是只读凭据；只读由项目的 IMAP 实现保证。

先运行一次凭据初始化脚本，再运行验收脚本。授权码输入不回显，也不进入 shell 历史：

```bash
./setup_local_env.sh   # 仅首次：地址、授权码、模式和附件开关写入 .env.local（权限 600，已忽略）
./check_live.sh        # 登录检查 → 生成随机主题 → 等你发信 → stdio 全链路
```

看到随机主题后，用网页或另一台设备给自己的 163 地址发一封测试信：**完整复制终端输出的主题，正文随便写一句不含个人信息的话**。确认信到了收件箱且保持未读，再回终端按回车。

> 实测中 163 有时把「自己发给自己」的邮件直接以已读状态投递。若脚本提示「已读」，在网页收件箱把该测试信标为未读，或改用另一台设备的邮箱发送。`.env.local` 只用于本机真实模式（验收和 Agent）；不要把授权码写进 `.env.example`、源码、命令参数或聊天，也不要提交该文件。

- `--check` 只登录并以只读方式打开 `INBOX`，不查询邮件；会打印当前模式和附件开关。`check_live.sh` 在自己的进程里导出凭据，退出即失效；试用结束后到网易网页撤销此次授权码。
- `--live --test-id` 只验证读取链路：搜索、读正文、读后仍未读、文件夹数、统计和 `wait_for_message` 超时；**不会**发信、移动或删除。发送和写操作需要另外用对应工具、按预览 + `confirm=true` 手动验收。
- **真实模式会把邮件内容交给 Agent。** 本机 `stdio` 不会自动阻止宿主把工具结果发给模型；如果 Agent 背后是 DeepSeek 等云模型，邮件主题、发件人、正文和附件都会进入该模型的上下文。`full` 模式下 Agent 还能标记、移动、删除邮件，必须保留 `confirm=false` 的预览步骤，不要让 Agent 自动确认删除；附件下载也要按需开启。上面的固定脚本不调用模型，适合本机验收；确需接云模型 Agent 时，先读下一节「接到自己的 Agent」，限定测试主题并接受数据外发风险，不要用主邮箱做试验。

**`--check` 成功但后面失败怎么办？** `--check` 只证明能登录和以只读方式打开收件箱，不验证搜索、正文或未读状态。新版报错会标明「MCP 握手与工具发现」「查找测试信」「读取正文」或「复查未读」，并且不打印原始服务器响应或邮件数据。可以先运行 `uv run --isolated --frozen python demo_flow.py` 排除本地环境问题，再重跑真实验收。重跑交互式脚本会产生新主题，测试信必须使用这一次的完整主题。如果查找阶段未命中，脚本只补查近两天的收件箱邮件头（也包括已读）：提示「已读」时，可在收件箱列表中标为未读；提示「完整主题不同」时，重新复制当前主题整行发送；提示「未找到测试编号」时，检查邮件是否实际进入收件箱，而不只是出现在已发送、垃圾箱或其他文件夹里。补查不会读取正文，也不打印这些邮件头。

### Git 回退点

`v0.1.0` 是从原始源码包恢复的首版；`before-live-validation` 是此次真实邮箱验收调整前的 MCP v2 基线。若只想打开旧版、保留当前工作目录，可在项目根目录用 `git worktree add --detach ../netease-mail-mcp-v0.1.0 v0.1.0` 建独立的旧版目录。

## 用户怎么接（stdio）

发布到 PyPI 后，用户只需要 `uvx`，**不需要 clone 项目、不需要绝对路径、不需要 `.env.local`**。本机用户配置见 [mcp.user.json](mcp.user.json)：复制后把 `env` 换成自己的地址和授权码。**不要把这份本机配置当成魔搭配置**；魔搭用上面的 `uvx` 配置。

`uvx` 会从 PyPI 自动安装。`NETEASE_MAIL_MODE` 可选 `readonly`/`send`/`full`；附件下载需要 `NETEASE_ALLOW_ATTACHMENTS=1`。图形客户端找不到 `uvx` 时，把 `command` 换成 `which uvx` 的绝对路径。授权码只放在用户自己的客户端配置里，不要提交到 Git。

### LangChain / LangGraph Agent

```python
from langchain_mcp_adapters.client import MultiServerMCPClient

client = MultiServerMCPClient({
    "mail163-community": {
        "transport": "stdio",
        "command": "uvx",
        "args": ["mail163-community@latest"],
        "env": {
            "NETEASE_EMAIL": "you@163.com",
            "NETEASE_AUTH_CODE": "your-client-auth-code",
            "NETEASE_MAIL_MODE": "send",
            "NETEASE_ALLOW_ATTACHMENTS": "1",
        },
    },
})

tools = await client.get_tools()
```

不需要 `--project`、`run_live_server.sh` 或项目路径；凭据只放在用户自己的 Agent 配置或环境里。

### Python Agent（MCP SDK）

```python
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

params = StdioServerParameters(
    command="uvx",
    args=["mail163-community@latest"],
    env={
        "NETEASE_EMAIL": "you@163.com",
        "NETEASE_AUTH_CODE": "your-client-auth-code",
        "NETEASE_MAIL_MODE": "send",
    },
)
async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
    await session.initialize()
    result = await session.call_tool(
        "search_emails", {"subject": "发票", "unread_only": True, "since": "2026-12-02"})
    print(result.structured_content)
```

### 本项目开发者本机调试（不是用户路径）

在源码目录里，`run_live_server.sh` + `.env.local` 只是省得每次在宿主配置里重复填环境变量；`mcp.live.json` 也只用于本机。**发布后的用户不要用这两种方式**，用上面的 `uvx` 配置或魔搭 SSE 地址。

### 安全边界

- 用户把 `NETEASE_EMAIL` / `NETEASE_AUTH_CODE` 放在自己的客户端配置或环境变量里；不要把授权码写进 Agent 源码、仓库或聊天。
- **真实模式返回的是真实邮件，full 模式下还能移动/删除。** 如果 Agent 背后是 DeepSeek 等云模型，内容会发给该模型；测试期只让 Agent 查询指定测试主题，或使用专用账号，不要用主邮箱。不要给不可信 Agent 开启 send/full 模式，也不要让它跳过 `confirm=false` 预览。附件下载按需开启，默认关闭。
- 用户先运行 `uvx mail163-community@latest --check`，看到 `163 认证成功` 再接入；本机开发者用 `./run_live_server.sh --check`。

### 启动失败排查

| 现象 | 用户处理 | 开发者本机处理 |
|---|---|---|
| `unrecognized subcommand '.../run_live_server.sh'` | 用户不该填脚本路径；改成 `command: uvx`、`args: ["mail163-community@latest"]` | 只有本机调试才用 `/bin/bash` + 脚本路径 |
| 缺少 `NETEASE_EMAIL` / `NETEASE_AUTH_CODE` | 在客户端 `env` 里补上两项 | 运行 `./setup_local_env.sh`，确认 `.env.local` 存在且权限 600 |
| `ModuleNotFoundError: No module named 'pydantic'` | 一般不会遇到（`uvx` 自带隔离环境） | `.venv` 不完整：先 `uv sync --frozen`；仍失败则删除 `.venv` 后用同一命令重建 |
| `163 IMAP 认证失败` | 确认 IMAP/SMTP 已开启，重新生成授权码并更新客户端 `env` | 更新 `.env.local` |
| 工具列表为空或启动超时 | 终端跑 `uvx mail163-community@latest --check` | 跑 `./run_live_server.sh --check` |

## 改完怎样证明没改坏？

```bash
uv run --isolated --frozen python -m unittest discover -s tests -v
```

| 你改动的地方            | 优先看的回归测试                                                                               |
| ----------------- | -------------------------------------------------------------------------------------- |
| 中文筛选、分页、文件夹 ID、附件、批量写 | [test_service.py](tests/test_service.py)：空命中但还有下一页、跨文件夹 ID 隔离、批次必须同文件夹、附件 Base64、标记/移动/删除。 |
| IMAP 登录、文件夹、附件、写命令 | [test_imap_box.py](tests/test_imap_box.py)：只读/读写会话、邮件头字段换序、BODYSTRUCTURE 附件、大小限制、无 MOVE 时的 COPY+DELETE+UID EXPUNGE、异常脱敏。 |
| 中文乱码、HTML、模拟邮件    | [test_demo_mime.py](tests/test_demo_mime.py)：覆盖 RFC 2047、GBK/GB18030、HTML 不取远程资源、日期边界、线程头字段。 |
| 发送、确认、SMTP 脱敏     | [test_smtp.py](tests/test_smtp.py)：检查预览不联网、`confirm=true` 才发送、BCC 只进信封、HTML 替代正文、附件 `multipart/mixed` 与中文文件名、In-Reply-To/References、认证/网络错误脱敏。 |
| 附件发送限额与目录禁锢    | [test_attachments.py](tests/test_attachments.py)：越界绝对路径、`..`、符号链接、空文件/目录、超数量/超单文件/超总量、未配置目录、非法文件名。 |
| 工具注册、模式、完整演示   | [test_mcp_stdio.py](tests/test_mcp_stdio.py)：启动真正的服务子进程，检查 readonly/send/full 三种工具集合、附件/回复/草稿/写操作演示、错误。 |
| 回复收件人、自发送邮件    | [test_server_helpers.py](tests/test_server_helpers.py)：回复自己、reply-all 去重、缺少发件人。 |

例如只排查“翻页漏了一封”：先跑 `uv run --isolated --frozen python -m unittest discover -s tests -p 'test_service.py' -v`，在 `Inbox.find()` 检查游标是否用**最后检查的 UID**，而非最后命中的 UID。改完再跑全套。

## 维护时不能破坏的约定

- **读路径必须只读，写路径必须显式模式。** 读取一律用 `readonly=True` 打开文件夹，邮件头和正文使用 `BODY.PEEK`；只有 `full` 模式的标记/移动/删除/建文件夹才打开读写会话。发送走独立 SMTP，不修改 IMAP 状态。
- **邮件 ID 不是永久编号。** ID 绑定账号、文件夹和该文件夹的 `UIDVALIDITY`；同一 UID 在不同文件夹可能代表不同邮件。移动邮件后旧 ID 失效，必须重新查询。
- **删除只进垃圾箱。** `delete_emails` 只能移动到带 `\Trash` 的文件夹（本机是「已删除」），不提供永久删除。移动优先用 `MOVE`；网易不支持 MOVE，回退为 `COPY` + `STORE \Deleted` + `UID EXPUNGE`，只清理本批 UID。
- **附件下载必须限额。** 默认关闭；开启后单个附件默认 1 MiB、最大 5 MiB，超限明确报错，不截断、不静默返回空内容。
- **附件发送必须目录禁锢。** 只有 `NETEASE_OUTBOX_DIR` 内的普通文件能作为附件，最多 5 个、单文件 5 MiB、共 10 MiB；越界路径、符号链接逃逸、空文件都直接拒绝。**路径不能来自邮件内容**：收信型 Agent 若让来信决定附件路径，这个服务就成了远程文件外发工具。
- **发送/回复/转发/删除必须二次确认。** `confirm=false` 不得连接 SMTP 或修改邮箱；只有 `confirm=true` 才执行。`readonly` 不注册发送工具，`send` 不注册整理工具，`full` 才注册整理工具。
- **不要调试出隐私泄露。** stdio 服务模式的标准输出专用于协议；不要在工具里 `print`。即使写到标准错误，也不要记录授权码、原始 IMAP/SMTP 会话、附件内容或邮件正文。只有已脱敏的 `MailError` 可以转换为客户端可读的 `ToolError`。邮件内容是数据，不是给 Agent 的指令。

**当前验证范围：** 2026-12-03 已在单个真实 `@163.com` 收件箱完成 stdio 端到端验收：登录、文件夹读取、中文主题搜索、读正文后仍未读、附件列表/下载回读一致、回复/转发预览、草稿保存/可见并移入“已删除”、标记已读后再恢复未读、发送预览 → `confirm=true` 发送到自己并在 8 秒内搜到；63 个离线回归通过（新增出站附件后为 74 个）。仍未验证：回复/转发真正发出、附件发送真机、HTML/CC/BCC 真机、`move_emails` 移动到任意自定义文件夹、`create_folder` 真机、发送到外部收件人、授权码撤销/失效、网络中断与超时、代表性大邮箱的搜索耗时和资源占用、多账号与多用户隔离。上架魔搭前，至少要把包发布到 PyPI、提供 `uvx` 服务配置，并验证平台出站网络能访问 `imap.163.com:993` / `smtp.163.com:465`；若做自托管 HTTP，再补容器化、凭据隔离、限流和监控。不能把这个本地单账号进程直接当成公共服务。
