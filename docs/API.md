# 插件 Web API

全部路由注册在 `/astrbot_plugin_shipyardneo_manager/...`，由 Dashboard 代理为：

```text
/api/v1/plugins/extensions/astrbot_plugin_shipyardneo_manager/<route>
```

控制台前端通过 Bridge（`apiGet` / `apiPost` / `upload` / `download`）调用，**不带**插件名前缀，也不传 query 字符串（query 走第二个参数）。

- 成功：直接返回业务 JSON（不带 `data` 包装，避免 Bridge 解包歧义）。
- 失败：`error_response(message, data={code, details})` + 对应 HTTP 状态码；Bridge 侧 reject 为 `Error(message)`。
- 写操作：受 `read_only` 约束，未授权返回 403。例外：`settings*` 写操作不受 `read_only` 限制（否则无法关闭只读）。

## 概览与诊断

| 方法 | 路径 | 参数 | 返回 |
| --- | --- | --- | --- |
| GET | `overview` | – | `health`、`counts`、`total`、`expiring_soon`、`gc`、`recent_jobs`、`instance` |
| GET | `diagnostics` | – | `instance`（脱敏）、`instances`、`current_instance`、`settings`、`health`、`data_dir`、`job_concurrency` |
| GET | `instances` | – | 已配置实例与当前选择 |
| POST | `instances/select` | `id` | 记住当前 Dashboard 用户的实例选择 |
| GET | `probe` | – | `{available, bindings[], error}`，AstrBot 会话→沙箱绑定 |
| GET | `events` | `sandbox_id?` | SSE：`data: {"events":[{"type":"job|audit",...}]}`，含 keepalive；与其他路由同一鉴权，按当前实例过滤 |

## 沙箱

| 方法 | 路径 | 参数 | 说明 |
| --- | --- | --- | --- |
| GET | `sandboxes` | `status`、`cursor`、`limit`、`q`、`containers` | `q` 走本地台账（别名/标签/备注/ID）；`containers=1` 时按需聚合前 50 个就绪沙箱的容器健康，响应含 `containers_aggregated` |
| POST | `sandboxes` | `profile`、`ttl`、`cargo_id`、`alias`、`wait` | `wait` ≤120s，等待就绪 |
| GET | `sandboxes/<sid>` | – | 含 `containers`（仅 ready 时返回） |
| POST | `sandboxes/<sid>/ttl` | `extend_by` | 不能复活已过期沙箱 |
| POST | `sandboxes/<sid>/keepalive` | – | 只重置 idle 计时 |
| POST | `sandboxes/<sid>/stop` | – | 保留 Cargo |
| POST | `sandboxes/<sid>/delete` | – | 永久删除沙箱 |
| POST | `sandboxes/batch` | `action`(stop/keepalive/ttl/delete)、`ids[]`、`extend_by?` | 逐条返回 `{id, ok, code?, message?}` |
| DELETE | `sandboxes/<sid>` | – | 同上，供 curl 使用 |

## 工作区

| 方法 | 路径 | 参数 | 说明 |
| --- | --- | --- | --- |
| GET | `files` | `sandbox_id`、`path` | 目录列表，`path` 缺省 `.` |
| GET | `files/content` | `sandbox_id`、`path` | 文本 + `etag`，超限返回 `too_large` |
| POST | `files/content` | `sandbox_id`、`path`、`content`、`etag?` | etag 不匹配返回 `stale_file` |
| PUT | `files/content` | 同上 | 供 curl 使用 |
| POST | `files/delete` | `sandbox_id`、`path` | Bridge 没有 DELETE |
| POST | `files/create` | `sandbox_id`、`path`、`kind`(file/directory)、`content?` | 需要 shell 能力；文件已存在返回 409 |
| POST | `files/rename` | `sandbox_id`、`from`、`to` | 需要 shell 能力；源缺失 404、目标存在 409 |
| POST | `files/upload-intent` | `sandbox_id`、`directory`、`filename` | 返回 `token`（5 分钟） |
| POST | `files/upload/<token>` | multipart `file` | 上传到 intent 指定目录 |
| POST | `files/upload-chunk/<token>/<index>/<total>` | multipart `file` | 分片上传单片；返回 202，最后一片返回 201 |
| GET | `files/download` | `sandbox_id`、`path` | 流式下载 |
| GET | `files/download-data` | `sandbox_id`、`path` | 小文件 base64 兜底下载（WebUI 用） |

## 执行与历史

| 方法 | 路径 | 参数 | 说明 |
| --- | --- | --- | --- |
| POST | `exec/python` | `sandbox_id`、`code`、`timeout?`、`description?`、`tags?` | 202 → `job` |
| POST | `exec/shell` | `sandbox_id`、`command`、`timeout?`、`cwd?`、`description?`、`tags?` | 202 → `job` |
| POST | `exec/browser` | `sandbox_id`、`cmd`、`timeout?`、`description?`、`tags?` | 202 → `job`，需 browser 能力 |
| POST | `exec/screenshot` | `sandbox_id`、`full_page?`、`timeout?` | 同步截图，返回 `data_url`（`data:image/png;base64,...`）与文件名/大小 |
| POST | `exec/browser-batch` | `sandbox_id`、`commands[]`(≤20)、`timeout?`、`stop_on_error?` | 202 → `job`，合成一条历史 |
| GET | `jobs` | `limit` | 最近任务，新→旧 |
| GET | `jobs/<job_id>` | – | `pending/running/succeeded/failed/cancelled` |
| GET | `history` | `sandbox_id`、`exec_type`、`success_only`、`limit`、`offset`、`tags`、`source`(agent/manager/chat)、`session_id` | `{entries,total}`；来源与会话筛选在插件侧对最近 500 条做分页 |
| GET | `sandboxes/<sid>/history/<eid>` | – | 单条执行详情 |
| POST | `sandboxes/<sid>/history/<eid>/annotate` | `description`、`tags`、`notes` | 更新注解 |

## 存储与规格

| 方法 | 路径 | 参数 | 说明 |
| --- | --- | --- | --- |
| GET | `cargos` | `managed`、`cursor`、`limit` | 省略 `managed` = 只看外部 Cargo |
| POST | `cargos` | `size_limit_mb`（1–65536） | 创建外部 Cargo |
| POST | `cargos/<cid>/delete` | – | 删除外部 Cargo |
| DELETE | `cargos/<cid>` | – | 供 curl 使用 |
| GET | `profiles` | `detail` | 含容器拓扑 |

## 运维与台账

| 方法 | 路径 | 参数 | 说明 |
| --- | --- | --- | --- |
| GET | `gc/status` | – | `{gc:{enabled,is_running,interval_seconds,tasks}}` |
| POST | `gc/run` | `tasks[]`、`include_idle` | `idle_session` 必须 `include_idle=true` |
| GET | `ledger/<sid>` | – | 台账条目 |
| POST | `ledger/<sid>` | `alias`、`tags[]`、`note` | 更新台账（不写回 Bay） |
| GET | `audit` | `limit`、`action`、`actor`、`q` | `{events, actions}`，新→旧 |
| GET | `audit/export` | – | 下载原始 JSONL |
| GET | `janitor/status` | – | 巡检配置、上次运行、最近告警 |
| POST | `janitor/run` | – | 立即执行一次只读巡检 |

## 设置与实例管理

| 方法 | 路径 | 参数 | 说明 |
| --- | --- | --- | --- |
| GET | `settings` | – | 有效设置、字段 schema、托管实例、AstrBot 配置发现结果 |
| POST | `settings` | `values{}` | 保存运行时覆盖并重建服务图；`read_only` 下仍允许修改设置 |
| POST | `settings/reset` | – | 删除 `settings.json`，恢复插件/AstrBot 配置 |
| POST | `settings/refresh` | – | 重新发现 AstrBot 配置文件并重建 |
| POST | `settings/instances` | `id?`、`base_id?`、`label`、`endpoint`、`access_token?`、`default_profile`、`default_ttl` | 新增/编辑托管实例；带 `base_id` 时为覆盖自动发现实例（不复制 token） |
| POST | `settings/instances/delete` | `id` | 删除托管实例或覆盖；自动发现实例本身不可删 |
| POST | `settings/instances/default` | `id` | 设置重启后的默认实例 |
| POST | `settings/instances/test` | `id?`、`endpoint?`、`access_token?` | 测试连接，不改变服务图 |

`settings` 响应中的 token 只返回 `token_hint`/`has_token`，不返回明文。托管实例 token 保存在 `plugin_data/<plugin>/settings.json`（`0600`）。

## curl 示例

需要 Dashboard 会话，或把路由暴露在其他入口时使用自己的鉴权：

```bash
BASE=http://127.0.0.1:6185/api/v1/plugins/extensions/astrbot_plugin_shipyardneo_manager

curl -s "$BASE/sandboxes?limit=5" -H "Cookie: ..." | jq .

curl -s -X POST "$BASE/sandboxes/sbx_abc123/delete" -H "Cookie: ..." | jq .
```
