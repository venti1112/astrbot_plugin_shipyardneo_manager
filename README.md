# Shipyard Neo 沙箱管理器（AstrBot 插件）

为 [Shipyard Neo](https://github.com/AstrBotDevs/shipyard-neo) 提供**运维控制台**与 `/sbm` 命令的 AstrBot 插件：

- 沙箱巡检：列表、详情、容器健康、TTL 倒计时、停止/删除/续期/保活
- 工作区：目录浏览、文本编辑、上传、下载、删除、新建文件/目录、重命名/移动
- 执行：Python / Shell / 浏览器命令执行与查看执行历史
- 存储：外部 Cargo 创建/删除，托管 Cargo 查看
- 规格：Profile 拓扑与能力仪表
- 运维：GC 状态与手动触发、只读巡检与告警、审计日志
- 批量：多选续期 / 保活 / 停止 / 删除（逐条结果回报）
- 多实例：一个面板管理多个 Bay
- 运行态探测：标出「AstrBot 在用」的沙箱及对应会话
- 本地台账：给没有名字的 Bay 沙箱加别名、标签、备注

## 安装

```bash
cd AstrBot/data/plugins
git clone https://github.com/venti1112/astrbot_plugin_shipyardneo_manager.git
```

重启 AstrBot，或在插件管理页重新加载。插件不新增任何 Python 依赖（复用 AstrBot 自带的 `httpx`）。

## 配置

连接信息默认**复用** AstrBot 已有的 Shipyard Neo 设置：

```text
配置 → AI → 能力 → 使用电脑能力 → 第三方沙箱环境 → Shipyard Neo
```

解析顺序（先命中者生效）：

1. 设置页的托管实例 / 覆盖（`settings.json`）
2. AstrBot 所有配置文件中的 `provider_settings.sandbox.shipyard_neo_*`（自动发现，按 endpoint+token 去重）
3. 插件配置里的 `instances`（JSON 数组，兼容）
4. 插件配置里的 `endpoint` / `access_token`
5. AstrBot 默认配置中的 `shipyard_neo_endpoint` / `..._access_token`
6. `credentials.json`（`$BAY_DATA_DIR`、当前目录、插件数据目录）
7. `http://127.0.0.1:8114`

插件**只读取** AstrBot 配置，不会写回；设置页只写插件自己的 `settings.json`。控制台的「运维 → 连接诊断」会显示地址、来源与令牌来源（不显示明文）。

| 配置项 | 默认 | 说明 |
| --- | --- | --- |
| `endpoint` | 空 | 留空则按上面的顺序回退 |
| `access_token` | 空 | 同上，`secret` 遮罩 |
| `default_profile` | `python-default` | 创建沙箱时的默认 Profile |
| `default_ttl` | `3600` | 0 表示永不过期 |
| `request_timeout` | `20` | 普通请求超时（秒） |
| `page_size` | `20` | 列表每页条数 |
| `max_text_kb` | `1024` | 编辑器上限，超出只能下载 |
| `max_upload_mb` | `32` | 单文件上传上限（WebUI 超过 8 MiB 自动分片） |
| `read_only` | `false` | 只读模式 |
| `instances` | 空 | 多实例 JSON 数组：`[{"id","label","endpoint","access_token"}]`；设置页会合并 AstrBot 配置文件发现结果，通常无需手写 |
| `janitor_enabled` | `false` | 后台只读巡检（不自动删任何东西） |
| `janitor_interval` | `300` | 巡检周期（秒） |
| `alert_umo` | 空 | 告警推送会话 UMO，空则只在「运维」页展示 |
| `alert_ttl_seconds` | `600` | TTL 预警阈值 |
| `alert_idle_seconds` | `1800` | 空闲孤儿判定阈值 |
| `alert_cooldown_seconds` | `21600` | 同类告警冷却 |
| `audit_max_mb` | `5` | 审计日志上限，超出轮转保留 3 份 |

## 控制台

WebUI → 插件 → **Shipyard Neo 沙箱管理器**，共 9 个页：

| 页 | 内容 |
| --- | --- |
| 概览 | 健康、沙箱计数、GC 状态、10 分钟内过期、最近执行、运行参数 |
| 沙箱 | 状态筛选、别名搜索、创建、详情抽屉（容器健康 + 台账）、容器健康列（按需聚合前 50 个）、续期/保活/停止/删除、多选批量、「AstrBot 在用」标记与所属配置文件 |
| 工作区 | 整页文件列表（名称/大小/路径/操作）+ 面包屑；点击文件弹出大编辑器（etag 乐观并发、Ctrl+S 保存、未保存提醒）；上传（大文件自动分片）/下载、删除、新建文件/目录、重命名 |
| 执行 | Python/Shell 切换、超时/描述/标签、任务轮询、输出面板；历史按来源/类型/会话筛选，点击会话可只看该会话 |
| 浏览器 | 单条/批量命令、超时、输出面板；自动检测当前沙箱的 `browser` 能力，不满足时可一键创建 `browser-python` 沙箱；「截图」按钮直接回传图片到页面 |
| 存储 | 外部/托管 Cargo 切换、创建、删除（带引用冲突提示） |
| Profile | 能力、资源、容器拓扑、一键用该 Profile 创建 |
| 运维 | GC 状态与任务勾选、危险任务确认弹窗、巡检状态与最近告警、审计日志（可导出）、连接诊断 |
| 设置 | 运行时参数热应用、AstrBot 配置文件自动发现、图形化实例增删改/覆盖/测试连接/设为默认 |

### 设置与多实例

- 设置页保存后会在进程内重建 gateway 与服务图；**正在运行的 Python/Shell/浏览器任务会被中断**，巡检会按新配置重启。
- 自动发现 `AstrBot → 配置文件` 中所有启用 `shipyard_neo` 的配置，按 `(endpoint, token)` 去重；同一个 Bay 只显示一个实例，并标注使用它的配置文件。
- 对自动发现的实例可以「覆盖」展示名、默认 Profile、默认 TTL，不复制 token；覆盖记录只保存引用。
- 「添加实例」用于独立的托管实例（endpoint + token），token 保存在 `plugin_data/<plugin>/settings.json`（权限 `0600`），页面只显示末四位。
- 合并优先级：面板托管实例 / 覆盖 > AstrBot 配置发现 > 插件 `endpoint` > `credentials.json` > 默认地址。
- `settings.json` 是面板覆盖层；「重置为插件配置」会删除它并回到插件/AstrBot 配置。

## 命令

全部命令**默认仅管理员**可用。

可在 WebUI「插件 → 管理行为 → 指令」中找到 `/sbm` 下的各子命令、`/sbsh`、`/sbpy`，把权限改为「所有人」「仅群聊限管理员」等；权限选择对所有配置文件生效。

```text
/sbm status                              健康、计数、GC
/sbm ls [status] [page]                  列表（status=all 表示全部）
/sbm info <sandbox_id>                   详情与容器健康
/sbm new [profile] [ttl] [alias]         创建（profile/ttl 默认取实例设置）
/sbm stop <sandbox_id>                   停止（保留工作区）
/sbm rm <sandbox_id>                     删除（级联托管存储）
/sbm ttl <sandbox_id> <seconds>          延长 TTL
/sbm keepalive <sandbox_id>              重置空闲计时（不延长 TTL）
/sbm history <sandbox_id> [count]        最近执行记录（含来源：Agent / 管理台 / 聊天命令）
/sbm umo                                 当前会话 UMO（用于配置 alert_umo）
/sbm profiles
/sbm gc status
/sbm gc run [tasks] [include_idle]       执行 GC（include_idle=true 回收空闲会话）
```

`/sbm` 参数按位置传递，例如 `/sbm ttl <sandbox_id> <seconds>`；每个参数的类型与说明可在 WebUI「插件 → 管理行为 → 指令」中查看。多个 GC 任务用逗号分隔，例如 `expired_sandbox,orphan_cargo`。

`keepalive` 与 `ttl` 语义不同：前者只重置**空闲计时**、不会延长 `expires_at`，也不会唤醒计算。

### 会话内快捷执行

```text
/sbsh <命令>     在当前会话的沙箱里执行 shell
/sbpy <代码>     在当前会话的沙箱里执行 Python
```

- 目标固定为**当前聊天会话**绑定到 AstrBot 的那个沙箱（读 `session_booter`），不能指定别的沙箱；会话还没被 Agent 用过则直接提示。
- 固定超时 30 秒；输出超过 1800 字符会截断（完整内容去控制台执行历史看）。
- 默认仅管理员可用，可在「插件 → 管理行为 → 指令」中调整；`read_only` 开启时拒绝执行；每次执行写入审计（`chat.shell` / `chat.python`）。
- 请谨慎：它和 Agent 共用同一个工作区与运行容器，执行写操作可能干扰正在跑的任务。

## 安全模型

- 删除沙箱 / 删除 Cargo / 执行 GC 在控制台需要一次确认弹窗；聊天命令仅管理员可用。
- GC 默认只跑 `expired_sandbox`、`orphan_cargo`、`orphan_container`；`idle_session` 会中断 AstrBot 正在使用的会话，必须显式勾选 + 确认。
- `read_only` 控制沙箱写权限；所有写操作都会被 Web API 的守卫拦截。设置页本身不受 `read_only` 限制（否则无法关闭只读）。
- 文件路径一律校验为 `/workspace` 相对路径，拒绝绝对路径、`..`、控制字符。
- 所有写操作写入 `plugin_data/<plugin>/audit.jsonl`（含失败与错误码）：WebUI 操作记 Dashboard 用户名，聊天命令记「昵称 (用户id)」，群聊再追加「@ 群名(群id)」，运维页可查询与导出。
- 巡检是**只读**的：只观察与告警，从不自动停止或删除沙箱。
- 控制台通过 SSE（`/events`）接收 job 状态与审计新增；SSE 走与其它接口相同的 Dashboard 鉴权（JWT 或 `plugin` scope 的 API Key），并**按当前实例过滤**事件；断开时自动重连，任务页仍保留轮询兜底。
- 多实例：设置页可设默认实例；Dashboard 用户切换按内存记录，重启后回到默认实例。AstrBot 多配置文件中的沙箱设置会自动发现并按 `(endpoint, token)` 去重。
- 运行态探测只读取宿主内部映射；AstrBot 若改动内部结构，探测会静默降级为「不可用」，不影响其余功能。
- 文本编辑使用 `etag`（内容 sha256 前 12 位）做乐观并发，避免覆盖 Agent 刚写入的文件。
- 打开编辑器前会按扩展名拦下图片/压缩包/Office 等二进制文件，并提供「下载」；后端读到非 UTF-8 内容时也会返回 `not_text` 而不是 `ship_error`。
- 新建/重命名走沙箱内 `mkdir`/`mv`，因此要求当前 Profile 具备 `shell` 能力；不满足时返回明确的 `capability_not_supported`。

## 兼容性

- 目标 AstrBot `>=4.30.0,<5`（开发基于 4.30.4）。
- 前端英文是「短语表 + DOM 翻译」方案，新增中文文案时需同步 `lang.js`（测试会检查覆盖率）。
- 命令处理器必须位于 `main.py`：AstrBot 通过 handler 的模块路径解析所属插件，子模块里的 handler 会被跳过（`Cannot find plugin for given handler module path`）。
- Bay API 使用 v1；所有出网调用集中在 `core/gateway.py`。

## 结构

```text
main.py                  # 装配 + 命令入口（/sbm 子命令、/sbsh、/sbpy）
core/                    # 配置、多实例 runtime、设置覆盖层、网关、错误、DTO、路径、令牌、上下文
domain/                  # 沙箱、文件、浏览器、执行、job、Cargo、Profile、历史、运维、台账、审计、巡检
adapters/web/            # Web API 路由（含 settings）、守卫、序列化、SSE
adapters/integrations/   # AstrBot 运行态与配置文件探测
adapters/commands/       # 命令实现、会话内执行
views/console/           # 无构建步骤的前端（原生 ESM，含 settings 页）
i18n/                    # 命令与错误文案（zh-CN / en-US）
.astrbot-plugin/i18n/    # 元数据、配置、视图文案
tests/                   # 单元 + 装配 + 跳过的联调冒烟
```

依赖方向只向下：`adapters → domain → core → Bay`。

## 开发

```bash
python3 -m venv .venv
.venv/bin/pip install httpx aiohttp pytest pyyaml
# 想要跑装配测试，需要 AstrBot 本体（可选）：
.venv/bin/pip install -e ../AstrBot --no-deps

.venv/bin/python -m unittest discover -s tests -t . -p "test_*.py"
```

联调冒烟（会创建并删除一个沙箱，只对一次性 Bay 使用）：

```bash
NEO_TEST_ENDPOINT=http://127.0.0.1:8114 NEO_TEST_TOKEN=sk-bay-... \
  .venv/bin/python -m unittest tests.integration.test_live_smoke -v
```

## 接口

- Web API 路由表：[`docs/API.md`](docs/API.md)
