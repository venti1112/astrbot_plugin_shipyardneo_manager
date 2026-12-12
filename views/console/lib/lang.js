// English rendering for the console chrome.
//
// AstrBot injects views into a sandboxed iframe, so nothing inherits from the
// dashboard. Instead of threading `t()` through every render call, this module
// translates rendered text nodes against a phrase table: only strings that
// exactly match a known UI phrase are replaced, so user data (aliases, paths,
// command output) is never touched.

const EN = {
  "及其内容": " and its contents",
  "(无代码)": "(no code)",
  "(无输出)": "(no output)",
  "AstrBot 会话": "AstrBot session",
  "AstrBot 在用": "In use by AstrBot",
  "AstrBot 当前没有持有沙箱会话。Agent 还没用过沙箱时这是正常的；用过之后这里会显示「AstrBot 在用」。":
    "AstrBot holds no sandbox sessions right now. This is normal until the Agent uses one; after that it will be marked \"In use by AstrBot\".",
  "AstrBot 会话": "AstrBot sessions",
  "控制台未接入 AstrBot：请从插件页重新打开本页面。":
    "The console is not connected to AstrBot: reopen this page from the plugin list.",
  "Bay 连接": "Bay connection",
  "Cargo 是挂载到 /workspace 的持久卷：托管型随沙箱创建与销毁，外部型独立存在、可跨沙箱复用。":
    "Cargo is a persistent volume mounted at /workspace: managed cargo follows the sandbox, external cargo outlives it and can be shared.",
  "GC 是全局操作，无法只针对单个沙箱；每次执行都会记录在 Bay 侧。":
    "GC is global and cannot target a single sandbox; every run is recorded on the Bay side.",
  "GC 状态": "GC status",
  "QQ官方": "QQ official",
  "Shipyard Neo 沙箱管理器": "Shipyard Neo sandbox manager",
  "TTL 剩余": "TTL left",
  "TTL（秒，0 为永久）": "TTL (seconds, 0 = never expires)",
  "idle_session 会回收正在运行的会话，可能中断 AstrBot 当前的 Agent 任务。确认后继续。":
    "idle_session reclaims running sessions and may interrupt the Agent task AstrBot is executing. Continue only if you are sure.",
  "上传": "Upload",
  "上次巡检没有发现告警。": "The last inspection found no alerts.",
  "下载": "Download",
  "不可达": "unreachable",
  "仅面板展示": "panel only",
  "任务": "Task",
  "例如 data": "e.g. data",
  "例如 notes.md": "e.g. notes.md",
  "例如：数据清洗环境": "e.g. data-cleaning box",
  "保存": "Save",
  "保存台账": "Save ledger",
  "保存备注": "Save note",
  "保活": "Keep alive",
  "停止": "Stop",
  "停止沙箱": "Stop sandbox",
  "健康": "Health",
  "先在「沙箱」页创建或选择一个沙箱。": "Create or pick a sandbox on the Sandboxes tab first.",
  "全部动作": "All actions",
  "全部状态": "All statuses",
  "关闭": "Close",
  "内容": "Content",
  "创建": "Create",
  "创建外部 Cargo": "Create external cargo",
  "创建沙箱": "Create sandbox",
  "删除": "Delete",
  "删除 Cargo": "Delete cargo",
  "删除或停止该沙箱会中断这个会话上正在执行的任务。":
    "Deleting or stopping this sandbox interrupts the task running in that session.",
  "删除条目": "Delete entry",
  "别名": "Alias",
  "别名 / ID": "Alias / ID",
  "别名只保存在本地台账，不会写回 Bay。": "Aliases live in the local ledger only; Bay is not modified.",
  "刷新": "Refresh",
  "刷新历史": "Refresh history",
  "剩余": "Left",
  "加载中…": "Loading…",
  "动作": "Action",
  "即将过期（10 分钟内）": "Expiring soon (within 10 minutes)",
  "取消": "Cancel",
  "只填新的名称（不含目录）；如需移动，请填写相对路径。":
    "Enter a new name (no directory), or a relative path to move it.",
  "可选：tag1,tag2": "optional: tag1,tag2",
  "可选：这次执行做了什么": "optional: what this run does",
  "台账已保存": "Ledger saved",
  "名称": "Name",
  "后台巡检已启用": "Background inspection is on",
  "后台巡检未启用（可手动运行）": "Background inspection is off (manual runs still work)",
  "后端": "Backend",
  "否": "no",
  "启动中": "starting",
  "启用": "enabled",
  "回收空闲会话（会中断正在使用的 Agent）": "Reclaim idle sessions (interrupts running agents)",
  "备注": "Note",
  "备注已保存": "Note saved",
  "外部": "External",
  "外部 Cargo": "External cargo",
  "外部 Cargo 不会随沙箱删除，可在多个沙箱间共享。":
    "External cargo is not deleted with the sandbox and can be shared.",
  "大小": "Size",
  "失败": "failed",
  "存储": "Storage",
  "存储（Cargo）": "Storage (cargo)",
  "审计日志": "Audit log",
  "容器": "Containers",
  "容量": "Capacity",
  "容量上限（MB）": "Size limit (MB)",
  "导出": "Export",
  "尚未执行 GC。": "No GC run yet.",
  "尚未执行。": "Not run yet.",
  "巡检": "Inspection",
  "工作区": "Workspace",
  "已保存": "Saved",
  "已停止": "Stopped",
  "已关闭": "off",
  "已关闭（仍可手动触发）": "off (manual trigger still works)",
  "已删除": "Deleted",
  "已启用": "enabled",
  "已就绪": "ready",
  "已延长 TTL": "TTL extended",
  "已提交，等待结果…": "Submitted, waiting for the result…",
  "已过期": "expired",
  "已配置告警会话": "alert session configured",
  "已重置空闲计时（TTL 未变）": "Idle timer reset (TTL unchanged)",
  "延长 TTL": "Extend TTL",
  "开始时间": "Started",
  "异常": "unhealthy",
  "微信": "WeChat",
  "成功": "ok",
  "手动执行 GC": "Run GC manually",
  "打开页面失败": "Failed to open this page",
  "托管": "Managed",
  "托管 Cargo": "Managed cargo",
  "执行": "Exec",
  "执行 GC": "Run GC",
  "执行 GC（含危险任务）": "Run GC (includes dangerous tasks)",
  "控制台启动失败": "Console failed to start",
  "描述": "Description",
  "搜索别名 / 标签 / ID": "Search alias / tag / ID",
  "搜索用户名 / 目标 / 动作": "Search user / target / action",
  "操作": "Actions",
  "文件已删除。选择左侧文件进行编辑。": "File deleted. Pick a file on the left to edit.",
  "新建文件": "New file",
  "新建文件夹": "New folder",
  "无": "none",
  "无权限或不可达": "no permission or unreachable",
  "暂时无法读取 AstrBot 的沙箱占用信息，「AstrBot 在用」标记不可用。":
    "AstrBot sandbox usage is unavailable right now; the \"In use by AstrBot\" marker is hidden.",
  "时间": "Time",
  "是": "yes",
  "最近执行": "Recent executions",
  "最近访问": "Last access",
  "未知": "unknown",
  "本地台账": "Local ledger",
  "查看": "View",
  "查询": "Query",
  "标签": "Tags",
  "标签（逗号分隔）": "Tags (comma separated)",
  "检查插件配置中的 endpoint 与 access_token，或到「运维」页查看连接诊断。":
    "Check endpoint and access_token in the plugin config, or open Diagnostics on the Ops tab.",
  "概览": "Overview",
  "正在运行": "running",
  "正常": "healthy",
  "每个沙箱及其托管工作区都会被删除，无法恢复。":
    "Every sandbox and its managed workspace will be deleted permanently.",
  "永久删除沙箱": "Delete sandbox permanently",
  "沙箱": "Sandboxes",
  "沙箱总数": "Sandboxes",
  "沙箱未运行（idle）。容器信息仅在会话就绪后可见。":
    "Sandbox is idle. Container details appear once a session is ready.",
  "没有 Cargo。": "No cargo.",
  "没有临近过期的沙箱。": "No sandbox is about to expire.",
  "没有匹配的沙箱。": "No matching sandbox.",
  "没有可用 Profile。": "No profile available.",
  "没有沙箱": "No sandbox",
  "清理": "Cleaned",
  "清理 TTL 过期沙箱": "Clean up expired sandboxes",
  "清理孤儿 Cargo": "Clean up orphan cargo",
  "清理孤儿容器": "Clean up orphan containers",
  "清空选择": "Clear selection",
  "版本": "Version",
  "状态": "Status",
  "用户": "User",
  "用此 Profile 创建": "Create with this profile",
  "留空使用默认": "leave empty for default",
  "目录为空。": "Directory is empty.",
  "目标": "Target",
  "确定": "OK",
  "确认": "Confirm",
  "私聊": "direct",
  "空闲": "idle",
  "立即巡检": "Inspect now",
  "等待就绪（秒）": "Wait until ready (seconds)",
  "类型": "Type",
  "级别": "Level",
  "结果": "Result",
  "续期": "Extend",
  "群聊": "group",
  "耗时": "Duration",
  "能力": "Capabilities",
  "至少选择一个任务": "Select at least one task",
  "详情": "Details",
  "语言": "Language",
  "请先选择沙箱": "Pick a sandbox first",
  "请求失败": "Request failed",
  "读取 GC 状态…": "Reading GC status…",
  "下载数据不完整": "Download data is incomplete",
  "读取中…": "Loading…",
  "处理中…": "Working…",
  "读取审计日志…": "Reading audit log…",
  "读取巡检状态…": "Reading inspection status…",
  "超时（秒）": "Timeout (seconds)",
  "路径": "Path",
  "跳过": "Skipped",
  "输入要延长的秒数。已过期沙箱不能复活；无限 TTL 的沙箱无需延长。":
    "Seconds to extend. Expired sandboxes cannot be revived; infinite TTL needs no extension.",
  "输入要延长的秒数（已过期沙箱无法延长）。":
    "Seconds to extend (expired sandboxes cannot be extended).",
  "输出已截断": "output truncated",
  "运维": "Ops",
  "运行": "Run",
  "运行中": "running",
  "运行参数": "Runtime settings",
  "还没有审计记录。": "No audit records yet.",
  "还没有执行记录。": "No executions yet.",
  "还没有通过管理器提交过执行。": "No execution has been submitted through the console yet.",
  "连接中…": "connecting…",
  "连接诊断": "Connection diagnostics",
  "选择左侧文件进行编辑。": "Pick a file on the left to edit.",
  "选择沙箱后显示执行历史。": "Pick a sandbox to see its execution history.",
  "配置来源": "Config source",
  "重命名": "Rename",
  "编辑": "Edit",
  "目录": "Folder",
  "放弃": "Discard",
  "放弃未保存的修改？": "Discard unsaved changes?",
  "该文件无法文本编辑": "This file cannot be edited as text",
  "浏览器": "Browser",
  "模式": "Mode",
  "单条命令": "Single command",
  "批量（每行一条）": "Batch (one per line)",
  "需要 Profile 具备 browser 能力（例如 browser-python）":
    "The profile must expose the browser capability (e.g. browser-python)",
  "至少填一条命令": "Enter at least one command",
  "请填写浏览器命令": "Enter a browser command",
  "浏览器命令由 Bay 转发给沙箱内的 browser 组件执行；批量模式会把多条命令合成一条执行历史记录。":
    "Browser commands are forwarded by Bay to the sandbox browser component; batch mode records all commands as one history entry.",
  "来源": "Source",
  "命令": "Command",
  "会话": "Session",
  "全部类型": "All types",
  "全部来源": "All sources",
  "管理台": "Console",
  "Agent/其它": "Agent / other",
  "未打标：Agent 工具调用 / 技能同步等":
    "untagged: Agent tool calls / skill sync, etc.",
  "未打标的执行：Agent 工具调用、技能同步等":
    "Untagged executions: Agent tool calls, skill sync, and other AstrBot internals",
  "聊天命令": "Chat command",
  "这个会话还没有执行记录。": "No executions recorded for this session yet.",
  "重试": "Retry",
  "钉钉": "DingTalk",
  "错误": "Error",
  "随沙箱删除": "deleted with the sandbox",
  "频道": "channel",
  "飞书": "Lark",
  "（已推送）": " (delivered)",
  " · 已覆盖": " · overridden",
  "AstrBot 配置文件": "AstrBot profile",
  "接口地址": "Endpoint",
  "接口地址不能为空": "Endpoint is required",
  "尚未截图": "No screenshot yet",
  "截图": "Screenshot",
  "截图中…": "Capturing…",
  "截图失败": "Screenshot failed",
  "正在截图…": "Capturing…",
  "令牌": "Token",
  "保存后立即生效：Bay 连接会重新建立，正在运行的 Python/Shell/浏览器任务会被中断，巡检会按新配置重启。":
    "Takes effect immediately: the Bay connection is rebuilt, running Python/Shell/browser jobs are interrupted, and the janitor restarts with the new settings.",
  "保存并应用": "Save and apply",
  "删除实例": "Delete instance",
  "刷新发现": "Refresh discovery",
  "实例": "Instance",
  "实例已保存": "Instance saved",
  "实例已删除": "Instance deleted",
  "实例管理": "Instances",
  "审计": "Audit",
  "将删除面板保存的所有覆盖值、托管实例和默认实例，恢复为 AstrBot / 插件配置。":
    "This removes every panel override, managed instance, and default instance, restoring AstrBot / plugin configuration.",
  "将移除这个面板托管实例，不会影响 AstrBot 配置。":
    "This removes the panel-managed instance; AstrBot configuration is not affected.",
  "将移除面板覆盖，恢复为 AstrBot 配置发现的结果。":
    "This removes the panel override and restores the discovered AstrBot profile.",
  "已保存并应用": "Saved and applied",
  "已刷新 AstrBot 配置发现": "AstrBot profile discovery refreshed",
  "已重置": "Reset complete",
  "当前": "Current",
  "未配置": "Not configured",
  "权限": "Access",
  "来自 AstrBot 配置文件": "From AstrBot profile",
  "没有发现 AstrBot 中启用 Shipyard Neo 的配置文件。":
    "No AstrBot profiles with Shipyard Neo enabled were found.",
  "测试": "Test",
  "测试连接": "Test connection",
  "添加实例": "Add instance",
  "留空保持不变": "Leave blank to keep current",
  "编辑实例": "Edit instance",
  "覆盖": "Override",
  "覆盖实例显示": "Override instance display",
  "设为默认": "Set as default",
  "设置": "Settings",
  "访问令牌": "Access token",
  "还没有可用实例。": "No instances available yet.",
  "重置": "Reset",
  "重置为插件配置": "Reset to plugin config",
  "默认 Profile": "Default profile",
  "默认 TTL": "Default TTL",
  "默认 TTL（秒）": "Default TTL (seconds)",
  "默认实例已更新": "Default instance updated",
  "默认": "Default",
  "创建 browser-python 沙箱": "Create browser-python sandbox",
  "创建中…": "Creating…",
  "当前沙箱没有 browser 能力，请选择 browser-python 沙箱":
    "This sandbox has no browser capability; select a browser-python sandbox",
  "无能力": "no capabilities",
  "没有可用沙箱": "No sandbox available",
  "浏览器环境": "Browser environment",
};

const RULES = [
  [/^已选 (\d+) 个$/, (m) => `${m[1]} selected`],
  [/^上次运行：(.*)$/, (m) => `Last run: ${m[1]}`],
  [/^周期 (.*)s$/, (m) => `interval ${m[1]}s`],
  [/^空闲回收 (.*)s$/, (m) => `idle reclaim ${m[1]}s`],
  [/^来源 (.*)$/, (m) => `source: ${m[1]}`],
  [/^已上传 (.*)$/, (m) => `Uploaded ${m[1]}`],
  [/^已创建 (.*)$/, (m) => `Created ${m[1]}`],
  [/^已重命名为 (.*)$/, (m) => `Renamed to ${m[1]}`],
  [/^已停止 (.*)$/, (m) => `Stopped ${m[1]}`],
  [/^将创建在 \/workspace\/(.*)$/, (m) => `Will be created under /workspace/${m[1]}`],
  [/^重命名 (.*)$/, (m) => `Rename ${m[1]}`],
  [/^永久删除 (\d+) 个沙箱$/, (m) => `Permanently delete ${m[1]} sandbox(es)`],
  [/^为 (\d+) 个沙箱延长 TTL$/, (m) => `Extend TTL for ${m[1]} sandbox(es)`],
  [/^批量(保活|停止|续期|删除)完成：(\d+) 个$/, (m) => `Batch ${EN[m[1]] || m[1]} done: ${m[2]}`],
  [/^(\d+) 成功，(\d+) 失败：(.*)$/, (m) => `${m[1]} ok, ${m[2]} failed: ${m[3]}`],
  [
    /^AstrBot 当前在 (\d+) 个沙箱上持有会话（标记为「AstrBot 在用」）。删除或停止这些沙箱会中断进行中的任务。$/,
    (m) =>
      `AstrBot holds sessions on ${m[1]} sandbox(es) (marked "In use by AstrBot"). Deleting or stopping them interrupts running tasks.`,
  ],
  [
    /^检测到 (\d+) 个会话，但都无法解析出沙箱 ID（可能不是 Shipyard Neo 沙箱）。$/,
    (m) =>
      `${m[1]} session(s) found but none exposed a sandbox id (they may not be Shipyard Neo sandboxes).`,
  ],
];

const ATTRS = ["placeholder", "title"];

function translate(value) {
  const text = String(value == null ? "" : value);
  const trimmed = text.trim();
  if (!trimmed) return null;
  const direct = EN[trimmed];
  if (direct) return text.replace(trimmed, direct);
  for (const [pattern, render] of RULES) {
    const match = trimmed.match(pattern);
    if (match) return text.replace(trimmed, render(match));
  }
  return null;
}

export function createTranslator(locale) {
  const enabled = !String(locale || "").toLowerCase().startsWith("zh");
  let observer = null;

  function translateTextNode(node) {
    const next = translate(node.nodeValue);
    if (next === null || next === node.nodeValue) return;
    node.nodeValue = next;
  }

  function translateElement(element) {
    for (const attr of ATTRS) {
      if (!element.hasAttribute(attr)) continue;
      const next = translate(element.getAttribute(attr));
      if (next !== null) element.setAttribute(attr, next);
    }
    if (element.tagName === "OPTION" && element.textContent) {
      const next = translate(element.textContent);
      if (next !== null) element.textContent = next;
    }
  }

  function walk(root) {
    if (!root) return;
    if (root.nodeType === Node.TEXT_NODE) {
      translateTextNode(root);
      return;
    }
    if (root.nodeType !== Node.ELEMENT_NODE && root.nodeType !== Node.DOCUMENT_NODE) return;
    if (root.nodeType === Node.ELEMENT_NODE) translateElement(root);
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT, {
      acceptNode: (node) => {
        if (node.nodeType === Node.ELEMENT_NODE) {
          const tag = node.tagName;
          if (tag === "SCRIPT" || tag === "STYLE" || tag === "TEXTAREA" || tag === "PRE") {
            return NodeFilter.FILTER_REJECT;
          }
        }
        return NodeFilter.FILTER_ACCEPT;
      },
    });
    let node = walker.nextNode();
    while (node) {
      if (node.nodeType === Node.TEXT_NODE) translateTextNode(node);
      else translateElement(node);
      node = walker.nextNode();
    }
  }

  function start(root) {
    if (!enabled || !root) return () => {};
    walk(root);
    if (typeof MutationObserver === "undefined") return () => {};
    observer = new MutationObserver((records) => {
      for (const record of records) {
        if (record.type === "characterData") translateTextNode(record.target);
        else if (record.type === "attributes") translateElement(record.target);
        else for (const node of record.addedNodes) walk(node);
      }
    });
    observer.observe(root, {
      childList: true,
      subtree: true,
      characterData: true,
      attributes: true,
      attributeFilter: ATTRS,
    });
    return () => {
      observer.disconnect();
      observer = null;
    };
  }

  return { enabled, start, translate };
}
