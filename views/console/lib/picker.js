import { el } from "./dom.js";
import { loadSandboxes, getState, setSandboxId } from "./store.js";

export async function sandboxPicker(api, { onChange } = {}) {
  const select = el("select", {});
  const refresh = async (force = false) => {
    const items = await loadSandboxes(api, { force });
    select.replaceChildren();
    if (!items.length) {
      select.append(el("option", { value: "" }, "没有沙箱"));
      return;
    }
    for (const item of items) {
      select.append(
        el(
          "option",
          { value: item.id },
          `${item.alias || item.id} · ${item.status}`,
        ),
      );
    }
    const current = getState().sandboxId || items[0].id;
    select.value = items.some((item) => item.id === current) ? current : items[0].id;
    setSandboxId(select.value);
  };
  select.refresh = refresh;

  select.addEventListener("change", () => {
    setSandboxId(select.value);
    if (onChange) onChange(select.value);
  });

  await refresh();
  return select;
}
