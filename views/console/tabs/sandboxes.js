import { badge, button, el, empty, field, table } from "../lib/dom.js";
import { fmtCountdown, fmtTime, parseSession, platformLabel, shortSession, typeLabel } from "../lib/format.js";
import { loadSandboxes, setSandboxId } from "../lib/store.js";

const STATUSES = ["", "ready", "idle", "starting", "failed", "expired"];

function ttlCell(item) {
  if (!item.expires_at) return "∞";
  if (item.expires_in !== null && item.expires_in !== undefined && item.expires_in <= 0) return "已过期";
  return fmtCountdown(item.expires_in);
}

function containerCell(item) {
  const containers = item.containers;
  if (!containers || !containers.length) return "—";
  const bad = containers.filter((container) => container.healthy === false);
  if (bad.length) {
    return el(
      "span",
      { class: "error-text", title: bad.map((container) => container.name).join(", ") },
      `异常 ${bad.length}`,
    );
  }
  return `正常 ${containers.length}`;
}

async function openCreate(ctx) {
  let profiles = [];
  try {
    profiles = (await ctx.api.get("profiles", { detail: "false" })).items || [];
  } catch (error) {
    ctx.ui.toast(error.message, "error");
  }

  const profile = el("select", {});
  for (const item of profiles) {
    const capabilities = (item.capabilities || []).join(",");
    profile.append(el("option", { value: item.id }, `${item.id}${capabilities ? ` (${capabilities})` : ""}`));
  }
  if (!profiles.length) profile.append(el("option", { value: "python-default" }, "python-default"));

  const ttl = el("input", { type: "number", min: "0", max: "604800", value: "3600" });
  const alias = el("input", { type: "text", placeholder: "例如：数据清洗环境" });
  const wait = el("input", { type: "number", min: "0", max: "120", value: "45" });
  const error = el("div", { class: "error-text" });

  const overlay = el(
    "div",
    { class: "modal" },
    el(
      "div",
      { class: "modal-panel" },
      el("h3", {}, "创建沙箱"),
      field("Profile", profile),
      el("div", { class: "row" }, field("TTL（秒，0 为永久）", ttl), field("等待就绪（秒）", wait)),
      field("别名", alias),
      el("div", { class: "hint" }, "别名只保存在本地台账，不会写回 Bay。"),
      error,
      el(
        "div",
        { class: "modal-actions" },
        button("取消", () => overlay.remove(), "ghost"),
        button(
          "创建",
          async () => {
            try {
              const created = await ctx.api.post("sandboxes", {
                profile: profile.value,
                ttl: Number(ttl.value || 0),
                alias: alias.value.trim(),
                wait: Number(wait.value || 0),
              });
              overlay.remove();
              setSandboxId(created.id);
              ctx.ui.toast(`已创建 ${created.id}（${created.status}）`, "ok");
              ctx.reload();
            } catch (err) {
              error.textContent = err.message;
            }
          },
          "primary",
        ),
      ),
    ),
  );
  document.body.append(overlay);
  alias.focus();
}

async function openDetail(ctx, item, binding) {
  const drawer = ctx.ui.drawer(item.alias || item.id, el("div", { class: "empty" }, "加载中…"));
  try {
    const detail = await ctx.api.get(`sandboxes/${item.id}`);
    const ledger = await ctx.api.get(`ledger/${item.id}`);

    const rows = (detail.containers || []).map((container) =>
      el(
        "tr",
        {},
        el("td", {}, container.name),
        el("td", {}, container.runtime_type),
        el("td", {}, container.status),
        el("td", {}, container.version || "-"),
        el(
          "td",
          {},
          el("span", { class: `dot ${container.healthy === null ? "warn" : container.healthy ? "ok" : "bad"}` }),
          container.healthy === null ? "未知" : container.healthy ? "健康" : "异常",
        ),
      ),
    );

    const alias = el("input", { type: "text", value: detail.alias || "" });
    const tags = el("input", { type: "text", value: (detail.tags || []).join(", ") });
    const note = el("textarea", { rows: "3" }, detail.note || "");

    const content = el(
      "div",
      { class: "tab" },
      el(
        "div",
        { class: "row" },
        badge(detail.status),
        el("span", {}, detail.id),
        el("span", { class: "hint" }, detail.profile),
      ),
      el(
        "div",
        { class: "hint" },
        `工作区 ${detail.cargo_id || "-"} · 能力 ${(detail.capabilities || []).join(", ") || "-"} · ` +
          `TTL 剩余 ${fmtCountdown(detail.expires_in)} · 创建于 ${fmtTime(detail.created_at)}`,
      ),
      el(
        "div",
        { class: "card" },
        el("h3", {}, "容器"),
        detail.containers && detail.containers.length ? table(["名称", "类型", "状态", "版本", "健康"], rows) : empty("沙箱未运行（idle）。容器信息仅在会话就绪后可见。"),
      ),
      binding
        ? el(
            "div",
            { class: "card" },
            el("h3", {}, "AstrBot 会话"),
            el(
              "div",
              { class: "session-cell" },
              `会话 ${binding.session_id || "-"}`,
            ),
            el(
              "div",
              { class: "hint" },
              `平台 ${platformLabel(parseSession(binding.session_id).platform)} · 类型 ${typeLabel(
                parseSession(binding.session_id).messageType,
              )} · 配置文件 ${binding.config_name || "-"} · Profile ${binding.profile || "-"} · ${
                binding.ready ? "已就绪" : "启动中"
              }${binding.endpoint ? ` · ${binding.endpoint}` : ""}`,
            ),
            el("div", { class: "hint" }, "删除或停止该沙箱会中断这个会话上正在执行的任务。"),
          )
        : null,
      el(
        "div",
        { class: "card" },
        el("h3", {}, "本地台账"),
        field("别名", alias),
        field("标签（逗号分隔）", tags),
        field("备注", note),
        el(
          "div",
          { class: "row" },
          button(
            "保存台账",
            async () => {
              try {
                await ctx.api.post(`ledger/${detail.id}`, {
                  alias: alias.value,
                  tags: tags.value.split(",").map((tag) => tag.trim()).filter(Boolean),
                  note: note.value,
                });
                ctx.ui.toast("台账已保存", "ok");
                ctx.reload();
              } catch (error) {
                ctx.ui.toast(error.message, "error");
              }
            },
            "primary",
          ),
          el("span", { class: "hint" }, ledger.entry ? `来源 ${ledger.entry.source}` : "尚无台账记录"),
        ),
      ),
      el(
        "div",
        { class: "row" },
        button("延长 TTL", () => promptTtl(ctx, detail), "ghost"),
        button("保活", () => keepalive(ctx, detail), "ghost"),
        button("停止", () => stopSandbox(ctx, detail), "ghost"),
        button("删除", () => removeSandbox(ctx, detail), "danger"),
      ),
    );
    drawer.setContent(content);
  } catch (error) {
    drawer.setContent(el("div", { class: "error-text" }, error.message));
  }
}

async function promptTtl(ctx, item) {
  const seconds = await ctx.ui.prompt({
    title: "延长 TTL",
    message: "输入要延长的秒数。已过期沙箱不能复活；无限 TTL 的沙箱无需延长。",
    defaultValue: "3600",
  });
  if (!seconds) return;
  try {
    await ctx.api.post(`sandboxes/${item.id}/ttl`, { extend_by: Number(seconds) });
    ctx.ui.toast("已延长 TTL", "ok");
    ctx.reload();
  } catch (error) {
    ctx.ui.toast(error.message, "error");
  }
}

async function keepalive(ctx, item) {
  try {
    await ctx.api.post(`sandboxes/${item.id}/keepalive`);
    ctx.ui.toast("已重置空闲计时（TTL 未变）", "ok");
    ctx.reload();
  } catch (error) {
    ctx.ui.toast(error.message, "error");
  }
}

async function stopSandbox(ctx, item) {
  const ok = await ctx.ui.confirm({
    title: "停止沙箱",
    message: `将销毁 ${item.id} 的运行容器，工作区数据保留。`,
    confirmLabel: "停止",
  });
  if (!ok) return;
  try {
    await ctx.api.post(`sandboxes/${item.id}/stop`);
    ctx.ui.toast("已停止", "ok");
    ctx.reload();
  } catch (error) {
    ctx.ui.toast(error.message, "error");
  }
}

async function removeSandbox(ctx, item) {
  const ok = await ctx.ui.confirm({
    title: "永久删除沙箱",
    message: `${item.id} 及其托管工作区会被级联删除，无法恢复。`,
    confirmLabel: "删除",
  });
  if (!ok) return;
  try {
    await ctx.api.post(`sandboxes/${item.id}/delete`);
    ctx.ui.toast("已删除", "ok");
    setSandboxId("");
    ctx.reload();
  } catch (error) {
    ctx.ui.toast(error.message, "error");
  }
}

export async function render(root, ctx) {
  const selected = new Set();
  const bound = new Map();
  let probe = { available: false, sessions: 0, bindings: [] };
  const statusFilter = el(
    "select",
    {},
    el("option", { value: "" }, "全部状态"),
    ...STATUSES.filter(Boolean).map((status) => el("option", { value: status }, status)),
  );
  const search = el("input", { type: "text", placeholder: "搜索别名 / 标签 / ID" });
  const body = el("div", { class: "card" });
  const batchBar = el("div", { class: "card", style: { display: "none" } });
  let visibleIds = [];

  function refreshBatchBar() {
    if (!selected.size) {
      batchBar.style.display = "none";
      batchBar.replaceChildren();
      return;
    }
    batchBar.style.display = "";
    batchBar.replaceChildren(
      el(
        "div",
        { class: "row" },
        el("strong", {}, `已选 ${selected.size} 个`),
        el("div", { class: "spacer" }),
        button("延长 TTL", () => batchTtl(), "ghost"),
        button("保活", () => runBatch("keepalive"), "ghost"),
        button("停止", () => runBatch("stop"), "ghost"),
        button("删除", () => batchDelete(), "danger"),
        button("清空选择", () => {
          selected.clear();
          refreshBatchBar();
          load();
        }, "ghost"),
      ),
    );
  }

  async function runBatch(action, extra) {
    try {
      const payload = { action, ids: [...selected], ...(extra || {}) };
      const result = await ctx.api.post("sandboxes/batch", payload);
      const failed = (result.results || []).filter((item) => !item.ok);
      if (failed.length) {
        const first = failed[0];
        ctx.ui.toast(
          `${result.ok} 成功，${result.failed} 失败：${first.id} ${first.message || first.code}`,
          "error",
        );
      } else {
        ctx.ui.toast(`批量${labelOf(action)}完成：${result.ok} 个`, "ok");
      }
      selected.clear();
      refreshBatchBar();
      load();
    } catch (error) {
      ctx.ui.toast(error.message, "error");
    }
  }

  function labelOf(action) {
    return { keepalive: "保活", stop: "停止", ttl: "续期", delete: "删除" }[action] || action;
  }

  async function batchTtl() {
    const seconds = await ctx.ui.prompt({
      title: `为 ${selected.size} 个沙箱延长 TTL`,
      message: "输入要延长的秒数（已过期沙箱无法延长）。",
      defaultValue: "3600",
    });
    if (!seconds) return;
    await runBatch("ttl", { extend_by: Number(seconds) });
  }

  async function batchDelete() {
    const ids = [...selected];
    const ok = await ctx.ui.confirm({
      title: `永久删除 ${ids.length} 个沙箱`,
      message: "每个沙箱及其托管工作区都会被删除，无法恢复。",
      confirmLabel: "删除",
    });
    if (!ok) return;
    await runBatch("delete");
  }

  async function loadProbe() {
    try {
      probe = await ctx.api.get("probe");
      bound.clear();
      for (const item of probe.bindings || []) {
        if (item.sandbox_id) bound.set(item.sandbox_id, item);
      }
    } catch (error) {
      probe = { available: false, sessions: 0, bindings: [], error: error.message };
    }
  }

  function probeHint() {
    if (!probe.available) {
      return "暂时无法读取 AstrBot 的沙箱占用信息，「AstrBot 在用」标记不可用。";
    }
    if (!probe.sessions) {
      return "AstrBot 当前没有持有沙箱会话。Agent 还没用过沙箱时这是正常的；用过之后这里会显示「AstrBot 在用」。";
    }
    if (!bound.size) {
      return `检测到 ${probe.sessions} 个会话，但都无法解析出沙箱 ID（可能不是 Shipyard Neo 沙箱）。`;
    }
    return `AstrBot 当前在 ${bound.size} 个沙箱上持有会话（标记为「AstrBot 在用」）。删除或停止这些沙箱会中断进行中的任务。`;
  }

  async function load() {
    body.replaceChildren(el("div", { class: "empty" }, "加载中…"));
    try {
      const params = { limit: 200, containers: 1 };
      if (statusFilter.value) params.status = statusFilter.value;
      if (search.value.trim()) params.q = search.value.trim();
      const data = await ctx.api.get("sandboxes", params);
      const items = data.items || [];
      visibleIds = items.map((item) => item.id);
      for (const id of [...selected]) {
        if (!visibleIds.includes(id)) selected.delete(id);
      }
      refreshBatchBar();
      if (!statusFilter.value && !search.value.trim()) {
        ctx.setSandboxes(items);
      }
      if (!items.length) {
        body.replaceChildren(empty("没有匹配的沙箱。"));
        return;
      }

      const selectAll = el("input", {
        type: "checkbox",
        checked: visibleIds.length > 0 && visibleIds.every((id) => selected.has(id)),
        onchange: (event) => {
          if (event.target.checked) visibleIds.forEach((id) => selected.add(id));
          else visibleIds.forEach((id) => selected.delete(id));
          refreshBatchBar();
          load();
        },
      });

      body.replaceChildren(
        table(
          [selectAll, "别名 / ID", "状态", "容器", "AstrBot 会话", "Profile", "能力", "TTL 剩余", "操作"],
          items.map((item) =>
            el(
              "tr",
              {},
              el(
                "td",
                {},
                el("input", {
                  type: "checkbox",
                  checked: selected.has(item.id),
                  onchange: (event) => {
                    if (event.target.checked) selected.add(item.id);
                    else selected.delete(item.id);
                    refreshBatchBar();
                  },
                }),
              ),
              el(
                "td",
                {},
                el("div", {}, item.alias || item.id),
                el("div", { class: "hint" }, item.id),
              ),
              el(
                "td",
                {},
                el(
                  "div",
                  { class: "status-cell" },
                  badge(item.status),
                  bound.has(item.id)
                    ? el(
                        "span",
                        { class: "badge inuse", title: bound.get(item.id).session_id || "" },
                        "AstrBot 在用",
                      )
                    : null,
                ),
              ),
              el("td", { class: "hint" }, containerCell(item)),
              el(
                "td",
                { class: "hint session-cell" },
                bound.has(item.id)
                  ? el(
                      "div",
                      {},
                      el(
                        "span",
                        { title: bound.get(item.id).session_id || "" },
                        shortSession(bound.get(item.id).session_id),
                      ),
                      bound.get(item.id).config_name
                        ? el("div", { class: "hint" }, bound.get(item.id).config_name)
                        : null,
                    )
                  : "—",
              ),
              el("td", {}, item.profile),
              el("td", { class: "hint" }, (item.capabilities || []).join(", ") || "-"),
              el("td", {}, ttlCell(item)),
              el(
                "td",
                {},
                el(
                  "div",
                  { class: "row" },
                  button("详情", () => openDetail(ctx, item, bound.get(item.id)), "tiny ghost"),
                  button("保活", () => keepalive(ctx, item), "tiny ghost"),
                  button("停止", () => stopSandbox(ctx, item), "tiny ghost"),
                  button("删除", () => removeSandbox(ctx, item), "tiny danger"),
                ),
              ),
            ),
          ),
        ),
      );
    } catch (error) {
      body.replaceChildren(el("div", { class: "error-text" }, error.message));
    }
  }

  await loadProbe();
  root.append(
    el(
      "div",
      { class: "tab-header" },
      el("h2", {}, "沙箱"),
      el("div", { class: "spacer" }),
      statusFilter,
      search,
      button("查询", () => load(), "ghost"),
      button("创建", () => openCreate(ctx), "primary"),
    ),
  );
  root.append(el("div", { class: "hint" }, probeHint()));
  root.append(batchBar);
  root.append(body);
  await load();
  await loadSandboxes(ctx.api, { force: true }).catch(() => {});
}
