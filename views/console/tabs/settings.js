import { button, el, field, table } from "../lib/dom.js";

const SCALAR_GROUPS = [
  {
    title: "运行参数",
    keys: [
      "request_timeout",
      "connect_timeout",
      "page_size",
      "max_text_kb",
      "max_upload_mb",
    ],
  },
  {
    title: "权限",
    keys: ["read_only", "default_locale"],
  },
  {
    title: "巡检",
    keys: [
      "janitor_enabled",
      "janitor_interval",
      "alert_umo",
      "alert_ttl_seconds",
      "alert_idle_seconds",
      "alert_cooldown_seconds",
    ],
  },
  {
    title: "审计",
    keys: ["audit_max_mb"],
  },
];

const NUMBER_RANGES = {
  request_timeout: { min: 3, max: 120, step: 1 },
  connect_timeout: { min: 1, max: 30, step: 1 },
  page_size: { min: 5, max: 200, step: 1 },
  max_text_kb: { min: 16, max: 8192, step: 16 },
  max_upload_mb: { min: 1, max: 256, step: 1 },
  janitor_interval: { min: 60, max: 3600, step: 10 },
  alert_ttl_seconds: { min: 60, max: 86400, step: 60 },
  alert_idle_seconds: { min: 300, max: 86400, step: 60 },
  alert_cooldown_seconds: { min: 60, max: 604800, step: 60 },
  audit_max_mb: { min: 1, max: 100, step: 1 },
  default_ttl: { min: 0, max: 604800, step: 60 },
};

function tr(ctx, key, fallback) {
  return ctx.bridge && ctx.bridge.t ? ctx.bridge.t(key, fallback) : fallback;
}

function schemaOf(data, key) {
  return (data.schema && data.schema[key]) || {};
}

function labelFor(ctx, data, key) {
  const schema = schemaOf(data, key);
  return tr(ctx, `config.${key}.description`, schema.description || key);
}

function hintFor(ctx, data, key) {
  const schema = schemaOf(data, key);
  return tr(ctx, `config.${key}.hint`, schema.hint || "");
}

function sourceLabel(ctx, source) {
  return tr(ctx, `source.${source || "default"}`, source || "-");
}

function instanceConfigs(instance) {
  return (instance.configs || []).map((item) => item.name || item.id).filter(Boolean);
}

function instanceRow(ctx, data, instance, actions) {
  const configs = instanceConfigs(instance);
  return el(
    "tr",
    {},
    el(
      "td",
      {},
      el("div", {}, instance.label || instance.id),
      el("div", { class: "hint" }, instance.id),
      instance.id === data.active_instance ? el("span", { class: "badge" }, "当前") : null,
      instance.id === data.default_instance ? el("span", { class: "badge" }, "默认") : null,
    ),
    el(
      "td",
      {},
      el("div", {}, sourceLabel(ctx, instance.source)),
      el("div", { class: "hint" }, instance.token_hint || "未配置"),
    ),
    el("td", { class: "hint" }, instance.endpoint),
    el("td", {}, instance.default_profile || "-"),
    el("td", {}, String(instance.default_ttl ?? "-")),
    el("td", { class: "hint" }, configs.join(", ") || "-"),
    el("td", {}, el("div", { class: "row" }, actions)),
  );
}

function openModal(ctx, title, body, onSave, extraActions) {
  const overlay = el("div", { class: "modal" });
  const close = () => overlay.remove();
  const actions = el(
    "div",
    { class: "modal-actions" },
    ...(extraActions || []),
    button("取消", close, "ghost"),
    button("保存", async () => {
      try {
        await onSave();
        close();
      } catch (error) {
        ctx.ui.toast(error.message, "error");
      }
    }, "primary"),
  );
  overlay.append(
    el(
      "div",
      { class: "modal-panel" },
      el("div", { class: "card-head" }, el("h3", {}, title), el("div", { class: "spacer" })),
      body,
      actions,
    ),
  );
  overlay.addEventListener("click", (event) => {
    if (event.target === overlay) close();
  });
  document.body.append(overlay);
}

function numericControl(key, value) {
  const range = NUMBER_RANGES[key] || { min: 0, step: 1 };
  return el("input", {
    type: "number",
    min: String(range.min ?? 0),
    max: range.max === undefined ? undefined : String(range.max),
    step: String(range.step ?? 1),
    value: value === undefined || value === null ? "" : String(value),
  });
}

function scalarControl(ctx, data, key) {
  const schema = schemaOf(data, key);
  const value = data.values ? data.values[key] : undefined;
  if (key === "default_locale") {
    const select = el(
      "select",
      {},
      el("option", { value: "zh-CN" }, "zh-CN"),
      el("option", { value: "en-US" }, "en-US"),
    );
    select.value = value === "en-US" ? "en-US" : "zh-CN";
    return { node: select, read: () => select.value };
  }
  if (schema.type === "bool") {
    const input = el("input", { type: "checkbox", checked: Boolean(value) });
    return { node: el("label", { class: "row" }, input), read: () => input.checked };
  }
  if (schema.type === "int" || schema.type === "float") {
    const input = numericControl(key, value);
    return {
      node: input,
      read: () => (input.value === "" ? undefined : Number(input.value)),
    };
  }
  const input = el("input", { type: "text", value: value === undefined || value === null ? "" : String(value) });
  return { node: input, read: () => input.value };
}

function scalarSection(ctx, data, group, controls) {
  const grid = el("div", { class: "grid" });
  for (const key of group.keys) {
    if (!schemaOf(data, key).type && !(data.schema && data.schema[key])) continue;
    const control = scalarControl(ctx, data, key);
    controls[key] = control.read;
    const hint = hintFor(ctx, data, key);
    grid.append(
      field(
        labelFor(ctx, data, key),
        el("div", {}, control.node, hint ? el("div", { class: "hint" }, hint) : null),
      ),
    );
  }
  return el("div", { class: "card" }, el("h3", {}, group.title), grid);
}

async function refreshAfter(ctx) {
  if (typeof ctx.refreshHealth === "function") {
    await ctx.refreshHealth();
  }
  ctx.reload();
}

function instanceModal(ctx, data, instance, options) {
  const override = options && options.override;
  const managed = options && options.managed;
  const isNew = !managed;
  const schema = data.schema || {};

  const label = el("input", { type: "text", value: (managed && managed.label) || (instance && instance.label) || "" });
  const profile = el("input", {
    type: "text",
    value: (managed && managed.default_profile) || (instance && instance.default_profile) || schema.default_profile?.default || "python-default",
  });
  const ttl = numericControl(
    "default_ttl",
    (managed && managed.default_ttl) ?? (instance && instance.default_ttl) ?? 3600,
  );

  const body = el("div", { class: "tab" });
  body.append(field("名称", label));

  let endpoint = null;
  let token = null;
  if (override) {
    body.append(
      field(
        "接口地址",
        el("div", { class: "hint" }, (instance && instance.endpoint) || "-"),
      ),
    );
    body.append(
      field(
        "令牌",
        el("div", { class: "hint" }, (instance && instance.token_hint) || "来自 AstrBot 配置文件"),
      ),
    );
  } else {
    endpoint = el("input", { type: "text", value: (managed && managed.endpoint) || (instance && instance.endpoint) || "" });
    token = el("input", {
      type: "password",
      placeholder: managed && managed.has_token ? "留空保持不变" : "Bay access token",
    });
    body.append(field("接口地址", endpoint));
    body.append(field("访问令牌", token));
  }

  body.append(field("默认 Profile", profile));
  body.append(field("默认 TTL（秒）", ttl));

  const testButton = button("测试连接", async () => {
    try {
      const payload = override
        ? { id: instance && instance.id }
        : {
            id: managed && managed.id,
            endpoint: endpoint && endpoint.value,
            access_token: token && token.value,
          };
      const result = await ctx.api.post("settings/instances/test", payload);
      if (result.ok) {
        ctx.ui.toast(`连接正常 · ${result.latency_ms}ms`, "ok");
      } else {
        ctx.ui.toast(`连接失败：${result.detail?.error || result.status_code || "unknown"}`, "error");
      }
    } catch (error) {
      ctx.ui.toast(error.message, "error");
    }
  }, "ghost");

  openModal(
    ctx,
    override ? "覆盖实例显示" : isNew ? "添加实例" : "编辑实例",
    body,
    async () => {
      const payload = {
        label: label.value.trim(),
        default_profile: profile.value.trim(),
        default_ttl: ttl.value === "" ? undefined : Number(ttl.value),
      };
      if (override) {
        payload.base_id = instance.id;
        if (managed && managed.id) payload.id = managed.id;
      } else {
        if (managed && managed.id) payload.id = managed.id;
        payload.endpoint = endpoint.value.trim();
        if (token.value.trim()) payload.access_token = token.value.trim();
        if (!payload.endpoint) throw new Error("接口地址不能为空");
      }
      await ctx.api.post("settings/instances", payload);
      ctx.ui.toast("实例已保存", "ok");
      await refreshAfter(ctx);
    },
    [testButton],
  );
}

function instanceSection(ctx, data) {
  const managed = data.managed_instances || [];
  const discovered = data.discovered_instances || [];
  const instances = data.instances || [];

  const findManaged = (instance) =>
    managed.find((item) => item.id === instance.id || item.base_id === instance.id) || null;
  const findDiscovered = (instance) =>
    discovered.find((item) => item.id === instance.id) || null;

  const rows = instances.map((instance) => {
    const own = findManaged(instance);
    const found = findDiscovered(instance);
    const actions = [];
    actions.push(
      button("测试", async () => {
        try {
          const result = await ctx.api.post("settings/instances/test", { id: instance.id });
          if (result.ok) {
            ctx.ui.toast(`连接正常 · ${result.latency_ms}ms`, "ok");
          } else {
            ctx.ui.toast(`连接失败：${result.detail?.error || result.status_code || "unknown"}`, "error");
          }
        } catch (error) {
          ctx.ui.toast(error.message, "error");
        }
      }, "ghost tiny"),
    );
    actions.push(
      button("设为默认", async () => {
        try {
          await ctx.api.post("settings/instances/default", { id: instance.id });
          ctx.ui.toast("默认实例已更新", "ok");
          await refreshAfter(ctx);
        } catch (error) {
          ctx.ui.toast(error.message, "error");
        }
      }, "ghost tiny"),
    );
    if (found && !own) {
      actions.push(
        button("覆盖", () => instanceModal(ctx, data, found, { override: true }), "tiny"),
      );
    }
    if (own) {
      actions.push(
        button("编辑", () => instanceModal(ctx, data, found || instance, { override: own.kind === "override", managed: own }), "tiny"),
      );
      actions.push(
        button("删除", async () => {
          const ok = await ctx.ui.confirm({
            title: "删除实例",
            message: own.kind === "override"
              ? "将移除面板覆盖，恢复为 AstrBot 配置发现的结果。"
              : "将移除这个面板托管实例，不会影响 AstrBot 配置。",
            confirmLabel: "删除",
          });
          if (!ok) return;
          try {
            await ctx.api.post("settings/instances/delete", { id: own.id });
            ctx.ui.toast("实例已删除", "ok");
            await refreshAfter(ctx);
          } catch (error) {
            ctx.ui.toast(error.message, "error");
          }
        }, "danger tiny"),
      );
    }
    return instanceRow(ctx, data, instance, actions);
  });

  const addButton = button("添加实例", () => instanceModal(ctx, data, null, {}), "primary");
  const refreshButton = button("刷新发现", async () => {
    try {
      await ctx.api.post("settings/refresh", {});
      ctx.ui.toast("已刷新 AstrBot 配置发现", "ok");
      await refreshAfter(ctx);
    } catch (error) {
      ctx.ui.toast(error.message, "error");
    }
  }, "ghost");

  const discoveredText = discovered.length
    ? discovered
        .map((item) => {
          const names = (item.configs || []).map((cfg) => cfg.name || cfg.id).filter(Boolean);
          return `${item.label}${names.length ? ` (${names.join(", ")})` : ""}${item.override_id ? " · 已覆盖" : ""}`;
        })
        .join("；")
    : "没有发现 AstrBot 中启用 Shipyard Neo 的配置文件。";

  return el(
    "div",
    { class: "card" },
    el(
      "div",
      { class: "card-head" },
      el("h3", {}, "实例管理"),
      el("div", { class: "spacer" }),
      refreshButton,
      addButton,
    ),
    rows.length
      ? table(
          ["实例", "来源", "接口地址", "默认 Profile", "默认 TTL", "AstrBot 配置文件", "操作"],
          rows,
        )
      : el("div", { class: "empty" }, "还没有可用实例。"),
    el("div", { class: "hint", style: { marginTop: "10px" } }, discoveredText),
  );
}

export async function render(root, ctx) {
  const data = await ctx.api.get("settings");
  const controls = {};

  root.append(
    el(
      "div",
      { class: "tab-header" },
      el("h2", {}, "设置"),
      el("div", { class: "spacer" }),
      el("span", { class: "hint" }, `配置覆盖：${(data.override_keys || []).join(", ") || "无"}`),
    ),
  );

  root.append(instanceSection(ctx, data));

  const form = el("div", { class: "tab" });
  for (const group of SCALAR_GROUPS) {
    form.append(scalarSection(ctx, data, group, controls));
  }

  const save = button("保存并应用", async () => {
    try {
      const values = {};
      for (const [key, read] of Object.entries(controls)) {
        const value = read();
        if (value !== undefined) values[key] = value;
      }
      await ctx.api.post("settings", { values });
      ctx.ui.toast("已保存并应用", "ok");
      await refreshAfter(ctx);
    } catch (error) {
      ctx.ui.toast(error.message, "error");
    }
  }, "primary");

  const reset = button("重置为插件配置", async () => {
    const ok = await ctx.ui.confirm({
      title: "重置为插件配置",
      message: "将删除面板保存的所有覆盖值、托管实例和默认实例，恢复为 AstrBot / 插件配置。",
      confirmLabel: "重置",
    });
    if (!ok) return;
    try {
      await ctx.api.post("settings/reset", {});
      ctx.ui.toast("已重置", "ok");
      await refreshAfter(ctx);
    } catch (error) {
      ctx.ui.toast(error.message, "error");
    }
  }, "danger");

  form.append(
    el(
      "div",
      { class: "card" },
      el(
        "div",
        { class: "hint" },
        "保存后立即生效：Bay 连接会重新建立，正在运行的 Python/Shell/浏览器任务会被中断，巡检会按新配置重启。",
      ),
      el("div", { class: "row", style: { marginTop: "10px" } }, save, reset),
    ),
  );
  root.append(form);
}
