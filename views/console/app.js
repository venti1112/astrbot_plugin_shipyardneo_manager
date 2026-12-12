import { clear, el } from "./lib/dom.js";
import { createApi } from "./lib/api.js";
import { createUi } from "./lib/ui.js";
import { createTranslator } from "./lib/lang.js";
import { createEventHub } from "./lib/events.js";
import { loadSandboxes, setSandboxes } from "./lib/store.js";

import * as overview from "./tabs/overview.js";
import * as sandboxes from "./tabs/sandboxes.js";
import * as files from "./tabs/files.js";
import * as exec from "./tabs/exec.js";
import * as browser from "./tabs/browser.js";
import * as cargo from "./tabs/cargo.js";
import * as profiles from "./tabs/profiles.js";
import * as ops from "./tabs/ops.js";
import * as settings from "./tabs/settings.js";

const TABS = [
  { id: "overview", label: "概览", module: overview },
  { id: "sandboxes", label: "沙箱", module: sandboxes },
  { id: "files", label: "工作区", module: files },
  { id: "exec", label: "执行", module: exec },
  { id: "browser", label: "浏览器", module: browser },
  { id: "cargo", label: "存储", module: cargo },
  { id: "profiles", label: "Profile", module: profiles },
  { id: "ops", label: "运维", module: ops },
  { id: "settings", label: "设置", module: settings },
];

function applyTheme(bridge, context) {
  const colors = context.themeColors || {};
  const root = document.documentElement.style;
  const dark = Boolean(context.isDark);
  const fallback = dark
    ? { bg: "#17171a", surface: "#202024", border: "#34343b", text: "#e8e8ec", muted: "#9d9da7" }
    : { bg: "#f6f6f7", surface: "#ffffff", border: "#dedee3", text: "#1d1d20", muted: "#66666f" };

  const set = (name, value, backup) => root.setProperty(name, value || backup);
  set("--neo-bg", colors.background, fallback.bg);
  set("--neo-surface", colors.surface, fallback.surface);
  set("--neo-surface-2", colors.secondary, fallback.surface);
  set("--neo-border", colors.border, fallback.border);
  set("--neo-text", colors["on-surface"] || colors.primaryText, fallback.text);
  set("--neo-muted", colors.secondaryText, fallback.muted);
  set("--neo-primary", colors.primary, dark ? "#78a9ff" : "#3b6fd4");
  set("--neo-danger", colors.error, "#d64545");
  document.body.dataset.theme = dark ? "dark" : "light";
}

export async function start() {
  try {
    await boot();
  } catch (error) {
    const detail = error && error.stack ? error.stack : String(error);
    if (typeof window.__neoFatal === "function") {
      window.__neoFatal("控制台启动失败", detail);
      return;
    }
    throw error;
  }
}

async function boot() {
  const bridge = window.AstrBotPluginView;
  if (!bridge || typeof bridge.ready !== "function") {
    throw new Error("控制台未接入 AstrBot：请从插件页重新打开本页面。");
  }
  const context = await bridge.ready();
  applyTheme(bridge, context);
  const translator = createTranslator(context.locale);
  translator.start(document.body);
  document.title = translator.translate(document.title) || document.title;
  bridge.onContext((next) => applyTheme(bridge, next));

  const busy = document.getElementById("busy");
  const api = createApi(bridge, {
    onBusy: (active) => {
      busy.hidden = !active;
    },
  });
  const ui = createUi(bridge);
  const events = createEventHub(bridge);
  events.start();
  const main = document.getElementById("main");
  const nav = document.getElementById("nav");
  const healthDot = document.getElementById("health");
  const healthText = document.getElementById("health-text");
  const instanceSelect = document.getElementById("instance");

  let currentTab = null;
  let cleanups = [];

  const ctx = {
    api,
    ui,
    events,
    bridge,
    onCleanup: (fn) => {
      cleanups.push(fn);
    },
    go: (id) => {
      location.hash = `#/${id}`;
    },
    reload: () => renderTab(currentTab),
    refreshHealth,
    setSandboxes,
  };

  function renderNav() {
    clear(nav);
    for (const tab of TABS) {
      nav.append(
        el(
          "button",
          {
            class: `nav-item ${tab.id === currentTab ? "active" : ""}`,
            onclick: () => ctx.go(tab.id),
            type: "button",
          },
          tab.label,
        ),
      );
    }
  }

  async function renderTab(id) {
    const tab = TABS.find((item) => item.id === id) || TABS[0];
    currentTab = tab.id;
    renderNav();
    for (const cleanup of cleanups.splice(0)) {
      try {
        cleanup();
      } catch (error) {
        // ignore a broken cleanup
      }
    }
    clear(main);
    const holder = el("div", { class: "tab" }, el("div", { class: "empty" }, "加载中…"));
    main.append(holder);
    try {
      clear(holder);
      await tab.module.render(holder, ctx);
    } catch (error) {
      holder.replaceChildren(
        el(
          "div",
          { class: "card" },
          el("h3", {}, "打开页面失败"),
          el("div", { class: "error-text" }, error && error.message ? error.message : String(error)),
          el("div", { class: "hint" }, "检查插件配置中的 endpoint 与 access_token，或到「运维」页查看连接诊断。"),
          el("div", { class: "row", style: { marginTop: "10px" } }, el("button", { onclick: () => renderTab(tab.id) }, "重试")),
        ),
      );
    }
  }

  function populateInstances(items, currentId) {
    if (!items || items.length <= 1) {
      instanceSelect.style.display = "none";
      instanceSelect.replaceChildren();
      return;
    }
    instanceSelect.style.display = "";
    instanceSelect.replaceChildren(
      ...items.map((item) => el("option", { value: item.id }, `${item.label} · ${item.endpoint}`)),
    );
    instanceSelect.value = currentId || items[0].id;
  }

  async function refreshHealth() {
    try {
      const data = await api.get("diagnostics");
      const ok = data.health && data.health.ok;
      healthDot.className = `dot ${ok ? "ok" : "bad"}`;
      healthText.textContent = ok ? `${data.instance.endpoint} · ${data.health.latency_ms}ms` : `${data.instance.endpoint} · 不可达`;
      populateInstances(data.instances || [], data.current_instance);
    } catch (error) {
      healthDot.className = "dot bad";
      healthText.textContent = error.message;
    }
  }

  instanceSelect.addEventListener("change", async () => {
    try {
      await api.post("instances/select", { id: instanceSelect.value });
      await refreshHealth();
      await renderTab(currentTab || "overview");
    } catch (error) {
      ui.toast(error.message, "error");
    }
  });

  async function routeFromHash() {
    const raw = (location.hash || "").replace(/^#\/?/, "");
    const id = TABS.some((tab) => tab.id === raw) ? raw : "overview";
    await renderTab(id);
  }

  window.addEventListener("hashchange", () => {
    routeFromHash();
  });

  document.getElementById("refresh").addEventListener("click", () => {
    refreshHealth();
    renderTab(currentTab || "overview");
  });

  await loadSandboxes(api).catch(() => {});
  await refreshHealth();
  await routeFromHash();
  window.__neoStarted = true;
  setInterval(refreshHealth, 30000);
}

void start();
