import { button, el, empty, table } from "../lib/dom.js";
import { fmtTime } from "../lib/format.js";

const TASKS = [
  { name: "expired_sandbox", label: "清理 TTL 过期沙箱", safe: true },
  { name: "orphan_cargo", label: "清理孤儿 Cargo", safe: true },
  { name: "orphan_container", label: "清理孤儿容器", safe: true },
  { name: "idle_session", label: "回收空闲会话（会中断正在使用的 Agent）", safe: false },
];

export async function render(root, ctx) {
  const statusCard = el("div", { class: "card" });
  const resultCard = el("div", { class: "card" }, empty("尚未执行 GC。"));
  const diagCard = el("div", { class: "card" });
  const janitorCard = el("div", { class: "card" }, empty("读取巡检状态…"));
  const auditCard = el("div", { class: "card" }, empty("读取审计日志…"));
  const auditAction = el("select", {}, el("option", { value: "" }, "全部动作"));
  const auditQuery = el("input", { type: "text", placeholder: "搜索用户名 / 目标 / 动作" });
  const checked = new Map(TASKS.map((task) => [task.name, task.safe]));

  async function load() {
    statusCard.replaceChildren(el("div", { class: "empty" }, "读取 GC 状态…"));
    try {
      const { gc } = await ctx.api.get("gc/status");
      statusCard.replaceChildren(
        el("h3", {}, "GC 状态"),
        el(
          "div",
          { class: "row" },
          el("span", { class: `dot ${gc.enabled ? "ok" : "warn"}` }),
          el("span", {}, gc.enabled ? "已启用" : "已关闭（仍可手动触发）"),
          el("span", { class: "hint" }, `周期 ${gc.interval_seconds || "-"}s`),
          el("span", { class: "hint" }, gc.is_running ? "正在运行" : "空闲"),
          gc.instance_id ? el("span", { class: "hint" }, gc.instance_id) : null,
        ),
        table(
          ["任务", "状态"],
          Object.entries(gc.tasks || {}).map(([name, state]) =>
            el("tr", {}, el("td", {}, name), el("td", { class: "hint" }, state && state.enabled ? "启用" : "关闭")),
          ),
        ),
      );
    } catch (error) {
      statusCard.replaceChildren(el("div", { class: "error-text" }, error.message));
    }
  }

  async function loadDiagnostics() {
    try {
      const data = await ctx.api.get("diagnostics");
      diagCard.replaceChildren(
        el("h3", {}, "连接诊断"),
        el(
          "div",
          { class: "hint" },
          `地址 ${data.instance.endpoint} · 来源 ${data.instance.source_label} · 令牌 ${data.instance.token_source} · ` +
            `健康 ${data.health.ok ? `正常 ${data.health.latency_ms}ms` : "不可达"} · 数据目录 ${data.data_dir}`,
        ),
      );
    } catch (error) {
      diagCard.replaceChildren(el("div", { class: "error-text" }, error.message));
    }
  }

  async function loadJanitor() {
    try {
      const status = await ctx.api.get("janitor/status");
      const alerts = status.last_alerts || [];
      janitorCard.replaceChildren(
        el(
          "div",
          { class: "card-head" },
          el("h3", {}, "巡检"),
          el("span", { class: `dot ${status.enabled ? "ok" : "warn"}` }),
          el("span", { class: "hint" }, status.enabled ? "后台巡检已启用" : "后台巡检未启用（可手动运行）"),
          el("span", { class: "hint" }, `周期 ${status.interval_seconds}s`),
          el("span", { class: "hint" }, status.alert_umo_configured ? "已配置告警会话" : "仅面板展示"),
          el("div", { class: "spacer" }),
          button("立即巡检", () => runJanitor(), "ghost"),
        ),
        el("div", { class: "hint" }, `上次运行：${status.last_run || "从未"}${status.last_delivered ? "（已推送）" : ""}`),
        alerts.length
          ? table(
              ["级别", "内容"],
              alerts.map((alert) =>
                el("tr", {}, el("td", {}, alert.kind), el("td", {}, alert.text)),
              ),
            )
          : empty("上次巡检没有发现告警。"),
      );
    } catch (error) {
      janitorCard.replaceChildren(el("div", { class: "error-text" }, error.message));
    }
  }

  async function runJanitor() {
    try {
      const result = await ctx.api.post("janitor/run");
      const count = (result.alerts || []).length;
      ctx.ui.toast(`巡检完成：检查 ${result.checked} 个沙箱，${count} 条告警`, count ? "info" : "ok");
      loadJanitor();
    } catch (error) {
      ctx.ui.toast(error.message, "error");
    }
  }

  async function loadAudit() {
    auditCard.replaceChildren(el("div", { class: "empty" }, "读取审计日志…"));
    try {
      const params = { limit: 100 };
      if (auditAction.value) params.action = auditAction.value;
      if (auditQuery.value.trim()) params.q = auditQuery.value.trim();
      const data = await ctx.api.get("audit", params);
      const events = data.events || [];
      const actions = data.actions || [];
      const current = auditAction.value;
      if (auditAction.options.length <= 1) {
        actions.forEach((action) => auditAction.append(el("option", { value: action }, action)));
        auditAction.value = current;
      }
      auditCard.replaceChildren(
        el(
          "div",
          { class: "card-head" },
          el("h3", {}, "审计日志"),
          auditAction,
          auditQuery,
          button("查询", () => loadAudit(), "ghost"),
          el("div", { class: "spacer" }),
          button(
            "导出",
            () =>
              ctx.api
                .download("audit/export", {}, "shipyard-neo-audit.jsonl")
                .catch((error) => ctx.ui.toast(error.message, "error")),
            "ghost",
          ),
        ),
        events.length
          ? table(
              ["时间", "用户", "动作", "目标", "结果"],
              events.map((event) =>
                el(
                  "tr",
                  {},
                  el("td", { class: "hint" }, fmtTime(event.ts)),
                  el("td", {}, event.actor || "-"),
                  el("td", {}, event.action),
                  el("td", {}, event.target || "-"),
                  el(
                    "td",
                    {},
                    event.result === "ok"
                      ? "成功"
                      : `失败${event.code ? `（${event.code}）` : ""}`,
                  ),
                ),
              ),
            )
          : empty("还没有审计记录。"),
      );
    } catch (error) {
      auditCard.replaceChildren(el("div", { class: "error-text" }, error.message));
    }
  }

  const taskInputs = TASKS.map((task) =>
    el(
      "label",
      { class: "row", style: { gap: "8px", alignItems: "flex-start" } },
      el("input", {
        type: "checkbox",
        checked: task.safe,
        onchange: (event) => checked.set(task.name, event.target.checked),
      }),
      el(
        "span",
        {},
        task.label,
        el("span", { class: "hint" }, ` ${task.name}`),
      ),
    ),
  );

  async function run() {
    const tasks = TASKS.filter((task) => checked.get(task.name)).map((task) => task.name);
    const includeIdle = tasks.includes("idle_session");
    if (!tasks.length) {
      ctx.ui.toast("至少选择一个任务", "error");
      return;
    }
    const ok = await ctx.ui.confirm({
      title: includeIdle ? "执行 GC（含危险任务）" : "执行 GC",
      message: includeIdle
        ? "idle_session 会回收正在运行的会话，可能中断 AstrBot 当前的 Agent 任务。确认后继续。"
        : `将执行：${tasks.join(", ")}`,
      confirmLabel: "执行",
    });
    if (!ok) return;
    try {
      const result = await ctx.api.post("gc/run", { tasks, include_idle: includeIdle });
      const rows = (result.results || []).map((item) =>
        el(
          "tr",
          {},
          el("td", {}, item.task_name),
          el("td", {}, String(item.cleaned_count)),
          el("td", {}, String(item.skipped_count)),
          el("td", { class: "hint" }, (item.errors || []).join("; ") || "-"),
        ),
      );
      resultCard.replaceChildren(
        el("h3", {}, `GC 结果 · ${fmtTime(new Date().toISOString())}`),
        el("div", { class: "hint" }, `清理 ${result.total_cleaned} 项 · 错误 ${result.total_errors} 项 · ${result.duration_ms}ms`),
        table(["任务", "清理", "跳过", "错误"], rows),
      );
      load();
    } catch (error) {
      ctx.ui.toast(error.message, "error");
    }
  }

  root.append(
    el(
      "div",
      { class: "tab-header" },
      el("h2", {}, "运维"),
      el("div", { class: "spacer" }),
      button("刷新", () => {
        load();
        loadDiagnostics();
        loadJanitor();
        loadAudit();
      }, "ghost"),
    ),
  );
  root.append(statusCard);
  root.append(
    el(
      "div",
      { class: "card" },
      el("h3", {}, "手动执行 GC"),
      el("div", { class: "tab", style: { gap: "6px" } }, ...taskInputs),
      el(
        "div",
        { class: "row", style: { marginTop: "12px" } },
        button("执行 GC", () => run(), "primary danger"),
        el("span", { class: "hint" }, "GC 是全局操作，无法只针对单个沙箱；每次执行都会记录在 Bay 侧。"),
      ),
    ),
  );
  if (ctx.events) {
    let auditTimer = null;
    ctx.onCleanup(
      ctx.events.on((event) => {
        if (event.type !== "audit") return;
        clearTimeout(auditTimer);
        auditTimer = setTimeout(() => loadAudit(), 800);
      }),
    );
    ctx.onCleanup(() => clearTimeout(auditTimer));
  }

  root.append(resultCard);
  root.append(janitorCard);
  root.append(auditCard);
  root.append(diagCard);
  await load();
  await loadDiagnostics();
  await loadJanitor();
  await loadAudit();
}
