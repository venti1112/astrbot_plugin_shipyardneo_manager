import { button, el, empty, table } from "../lib/dom.js";
import { fmtCountdown, fmtDuration, fmtTime } from "../lib/format.js";
import { loadSandboxes, setSandboxId } from "../lib/store.js";

function metric(label, value, sub) {
  return el(
    "div",
    { class: "metric" },
    el("div", { class: "label" }, label),
    el("div", { class: "value" }, String(value)),
    sub ? el("div", { class: "sub" }, sub) : null,
  );
}

function translateSource(bridge, source, fallback) {
  const key = `source.${source}`;
  const text = bridge && bridge.t ? bridge.t(key, "") : "";
  return text || fallback || source || "-";
}

function translateToken(bridge, tokenSource) {
  const key = `tokenSource.${tokenSource}`;
  const text = bridge && bridge.t ? bridge.t(key, "") : "";
  return text || tokenSource || "-";
}

function statusSummary(counts) {
  const order = ["ready", "idle", "starting", "failed", "expired"];
  const parts = order.filter((key) => counts[key]).map((key) => `${key} ${counts[key]}`);
  return parts.join(" · ") || "无";
}

export async function render(root, ctx) {
  root.append(
    el(
      "div",
      { class: "tab-header" },
      el("h2", {}, "概览"),
      el("div", { class: "spacer" }),
      button("刷新", () => ctx.reload(), "ghost"),
    ),
  );

  const data = await ctx.api.get("overview");
  const health = data.health || {};
  const gc = data.gc;

  root.append(
    el(
      "div",
      { class: "grid" },
      metric(
        "Bay 连接",
        health.ok ? "正常" : "不可达",
        health.ok ? `${health.latency_ms}ms · ${data.instance.endpoint}` : data.instance.endpoint,
      ),
      metric("沙箱总数", data.total ?? 0, statusSummary(data.counts || {})),
      metric(
        "GC",
        gc ? (gc.enabled ? (gc.is_running ? "运行中" : "已启用") : "已关闭") : "未知",
        gc ? `周期 ${gc.interval_seconds || "-"}s` : "无权限或不可达",
      ),
      metric(
        "配置来源",
        translateSource(ctx.bridge, data.instance.source, data.instance.source_label),
        `令牌：${translateToken(ctx.bridge, data.instance.token_source)}`,
      ),
    ),
  );

  const expiring = data.expiring_soon || [];
  root.append(
    el(
      "div",
      { class: "card" },
      el("h3", {}, "即将过期（10 分钟内）"),
      expiring.length
        ? table(
            ["别名 / ID", "Profile", "状态", "剩余"],
            expiring.map((item) =>
              el(
                "tr",
                {},
                el(
                  "td",
                  {},
                  el(
                    "button",
                    {
                      class: "ghost tiny",
                      onclick: () => {
                        setSandboxId(item.id);
                        ctx.go("sandboxes");
                      },
                    },
                    item.alias || item.id,
                  ),
                ),
                el("td", {}, item.profile),
                el("td", {}, item.status),
                el("td", {}, fmtCountdown(item.expires_in)),
              ),
            ),
          )
        : empty("没有临近过期的沙箱。"),
    ),
  );

  const jobs = data.recent_jobs || [];
  root.append(
    el(
      "div",
      { class: "card" },
      el("h3", {}, "最近执行"),
      jobs.length
        ? table(
            ["类型", "沙箱", "状态", "耗时", "开始时间"],
            jobs.map((job) =>
              el(
                "tr",
                {},
                el("td", {}, job.kind),
                el("td", {}, job.sandbox_id),
                el("td", {}, job.status),
                el("td", {}, fmtDuration(job.duration_ms)),
                el("td", {}, fmtTime(job.created_at)),
              ),
            ),
          )
        : empty("还没有通过管理器提交过执行。"),
    ),
  );

  const diagnostics = await ctx.api.get("diagnostics");
  root.append(
    el(
      "div",
      { class: "card" },
      el("h3", {}, "运行参数"),
      el(
        "div",
        { class: "hint" },
        `地址 ${diagnostics.instance.endpoint} · 数据目录 ${diagnostics.data_dir} · ` +
          `文本上限 ${diagnostics.settings.max_text_kb}KB · 上传上限 ${diagnostics.settings.max_upload_mb}MB · ` +
          `只读 ${diagnostics.settings.read_only ? "是" : "否"} · 运行中任务 ${diagnostics.job_concurrency}`,
      ),
    ),
  );

  await loadSandboxes(ctx.api);
}
