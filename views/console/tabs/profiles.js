import { button, el, empty } from "../lib/dom.js";

function containerRow(container) {
  return el(
    "div",
    { class: "hint" },
    `· ${container.name} (${container.runtime_type}) · 能力 ${(container.capabilities || []).join(", ") || "-"}`,
  );
}

export async function render(root, ctx) {
  const body = el("div", { class: "grid" });

  async function load() {
    body.replaceChildren(el("div", { class: "empty" }, "加载中…"));
    try {
      const data = await ctx.api.get("profiles", { detail: "true" });
      const items = data.items || [];
      if (!items.length) {
        body.replaceChildren(empty("没有可用 Profile。"));
        return;
      }
      body.replaceChildren(
        ...items.map((profile) =>
          el(
            "div",
            { class: "card" },
            el("h3", {}, profile.id),
            el("div", { class: "hint" }, profile.description || profile.image || ""),
            el(
              "div",
              { class: "row", style: { margin: "8px 0" } },
              ...(profile.capabilities || []).map((capability) =>
                el("span", { class: "badge" }, capability),
              ),
              el("span", { class: "hint" }, `空闲回收 ${profile.idle_timeout || "-"}s`),
            ),
            el("div", { class: "hint" }, JSON.stringify(profile.resources || {})),
            profile.containers && profile.containers.length
              ? el("div", { style: { marginTop: "8px" } }, ...profile.containers.map(containerRow))
              : null,
            el(
              "div",
              { class: "row", style: { marginTop: "10px" } },
              button(
                "用此 Profile 创建",
                async () => {
                  try {
                    const created = await ctx.api.post("sandboxes", { profile: profile.id, wait: 45 });
                    ctx.ui.toast(`已创建 ${created.id}`, "ok");
                    ctx.go("sandboxes");
                  } catch (error) {
                    ctx.ui.toast(error.message, "error");
                  }
                },
                "tiny primary",
              ),
            ),
          ),
        ),
      );
    } catch (error) {
      body.replaceChildren(el("div", { class: "error-text" }, error.message));
    }
  }

  root.append(
    el(
      "div",
      { class: "tab-header" },
      el("h2", {}, "Profile"),
      el("div", { class: "spacer" }),
      button("刷新", () => load(), "ghost"),
    ),
  );
  root.append(body);
  await load();
}
