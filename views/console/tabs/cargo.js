import { button, el, empty, field, table } from "../lib/dom.js";
import { fmtTime } from "../lib/format.js";

export async function render(root, ctx) {
  const scope = el(
    "select",
    {},
    el("option", { value: "" }, "外部 Cargo"),
    el("option", { value: "true" }, "托管 Cargo"),
  );
  const body = el("div", { class: "card" });

  async function load() {
    body.replaceChildren(el("div", { class: "empty" }, "加载中…"));
    try {
      const params = { limit: 200 };
      if (scope.value) params.managed = scope.value;
      const data = await ctx.api.get("cargos", params);
      const items = data.items || [];
      body.replaceChildren(
        items.length
          ? table(
              ["ID", "类型", "后端", "容量", "最近访问", "操作"],
              items.map((item) =>
                el(
                  "tr",
                  {},
                  el("td", {}, item.id),
                  el("td", {}, item.managed ? "托管" : "外部"),
                  el("td", {}, item.backend || "-"),
                  el("td", {}, item.size_limit_mb ? `${item.size_limit_mb} MB` : "-"),
                  el("td", { class: "hint" }, fmtTime(item.last_accessed_at)),
                  el(
                    "td",
                    {},
                    item.managed
                      ? el("span", { class: "hint" }, "随沙箱删除")
                      : button("删除", () => remove(item), "tiny danger"),
                  ),
                ),
              ),
            )
          : empty("没有 Cargo。"),
      );
    } catch (error) {
      body.replaceChildren(el("div", { class: "error-text" }, error.message));
    }
  }

  async function create() {
    const size = el("input", { type: "number", min: "1", max: "65536", placeholder: "留空使用默认" });
    const overlay = el(
      "div",
      { class: "modal" },
      el(
        "div",
        { class: "modal-panel" },
        el("h3", {}, "创建外部 Cargo"),
        field("容量上限（MB）", size),
        el("div", { class: "hint" }, "外部 Cargo 不会随沙箱删除，可在多个沙箱间共享。"),
        el(
          "div",
          { class: "modal-actions" },
          button("取消", () => overlay.remove(), "ghost"),
          button(
            "创建",
            async () => {
              try {
                const created = await ctx.api.post("cargos", {
                  size_limit_mb: size.value ? Number(size.value) : undefined,
                });
                overlay.remove();
                ctx.ui.toast(`已创建 ${created.id}`, "ok");
                load();
              } catch (error) {
                ctx.ui.toast(error.message, "error");
              }
            },
            "primary",
          ),
        ),
      ),
    );
    document.body.append(overlay);
  }

  async function remove(item) {
    const ok = await ctx.ui.confirm({
      title: "删除 Cargo",
      message: `${item.id} 会被永久删除；若仍被沙箱引用，Bay 会拒绝。`,
      confirmLabel: "删除",
    });
    if (!ok) return;
    try {
      await ctx.api.post(`cargos/${item.id}/delete`);
      ctx.ui.toast("已删除", "ok");
      load();
    } catch (error) {
      ctx.ui.toast(error.message, "error");
    }
  }

  scope.addEventListener("change", () => load());

  root.append(
    el(
      "div",
      { class: "tab-header" },
      el("h2", {}, "存储（Cargo）"),
      scope,
      el("div", { class: "spacer" }),
      button("刷新", () => load(), "ghost"),
      button("创建外部 Cargo", () => create(), "primary"),
    ),
  );
  root.append(
    el("div", { class: "hint" }, "Cargo 是挂载到 /workspace 的持久卷：托管型随沙箱创建与销毁，外部型独立存在、可跨沙箱复用。"),
  );
  root.append(body);
  await load();
}
