import { button, clear, el } from "./dom.js";

export function createUi(bridge) {
  const host = document.getElementById("toasts");
  const t = (key, fallback) => (bridge && bridge.t ? bridge.t(key, fallback) : fallback);

  function toast(message, kind = "info") {
    const node = el("div", { class: `toast ${kind}` }, message);
    host.append(node);
    setTimeout(() => node.remove(), kind === "error" ? 6000 : 3200);
  }

  function closeOnBackdrop(node) {
    node.addEventListener("click", (event) => {
      if (event.target === node) node.remove();
    });
  }

  function confirm({ title, message, confirmLabel = "确认", danger = true }) {
    return new Promise((resolve) => {
      const overlay = el(
        "div",
        { class: "modal" },
        el(
          "div",
          { class: "modal-panel" },
          el("h3", {}, title),
          typeof message === "string" ? el("div", { class: "hint" }, message) : message,
          el(
            "div",
            { class: "modal-actions" },
            button("取消", () => close(false), "ghost"),
            button(confirmLabel, () => close(true), danger ? "primary danger" : "primary"),
          ),
        ),
      );

      function onKey(event) {
        if (event.key === "Escape") close(false);
      }

      function close(result) {
        document.removeEventListener("keydown", onKey);
        overlay.remove();
        resolve(result);
      }

      overlay.addEventListener("click", (event) => {
        if (event.target === overlay) close(false);
      });
      document.addEventListener("keydown", onKey);
      document.body.append(overlay);
    });
  }

  function prompt({ title, message, defaultValue = "", placeholder = "" }) {
    return new Promise((resolve) => {
      const input = el("input", { type: "text", value: defaultValue, placeholder });
      const overlay = el(
        "div",
        { class: "modal" },
        el(
          "div",
          { class: "modal-panel" },
          el("h3", {}, title),
          message ? el("div", { class: "hint" }, message) : null,
          input,
          el(
            "div",
            { class: "modal-actions" },
            button("取消", () => close(null), "ghost"),
            button("确定", () => close(input.value.trim()), "primary"),
          ),
        ),
      );

      function close(value) {
        overlay.remove();
        resolve(value);
      }

      input.addEventListener("keydown", (event) => {
        if (event.key === "Enter") close(input.value.trim());
        if (event.key === "Escape") close(null);
      });
      closeOnBackdrop(overlay);
      document.body.append(overlay);
      input.focus();
      input.select();
    });
  }

  function drawer(title, content) {
    const body = el("div", { class: "tab" }, content);
    const overlay = el(
      "div",
      { class: "drawer" },
      el(
        "div",
        { class: "drawer-panel" },
        el(
          "div",
          { class: "drawer-head" },
          el("h3", {}, title),
          button("关闭", () => overlay.remove(), "ghost"),
        ),
        body,
      ),
    );
    closeOnBackdrop(overlay);
    document.body.append(overlay);
    return {
      body,
      close: () => overlay.remove(),
      setContent: (node) => {
        clear(body);
        body.append(node);
      },
    };
  }

  return { toast, confirm, prompt, drawer, t };
}
