import { button, el, field } from "../lib/dom.js";
import { fmtBytes, fmtDuration } from "../lib/format.js";
import { sandboxPicker } from "../lib/picker.js";
import { getState, setSandboxId } from "../lib/store.js";

const POLL_MS = 800;

export async function render(root, ctx) {
  const picker = await sandboxPicker(ctx.api, {});
  const mode = el(
    "select",
    {},
    el("option", { value: "single" }, "单条命令"),
    el("option", { value: "batch" }, "批量（每行一条）"),
  );
  const timeout = el("input", { type: "number", min: "1", max: "300", value: "60" });
  const description = el("input", { type: "text", placeholder: "可选：这次执行做了什么" });
  const editor = el("textarea", { rows: "8", spellcheck: "false" }, "goto https://example.com");
  const output = el("div", { class: "console" }, "尚未执行。");
  const jobMeta = el("div", { class: "hint" });
  const capabilityHint = el("div", { class: "hint" });
  const runButton = button("运行", () => run(), "primary");
  const screenshotButton = button("截图", () => captureScreenshot(), "ghost");
  const screenshotMeta = el("div", { class: "hint" }, "尚未截图");
  const screenshotImage = el("img", {
    alt: "screenshot",
    class: "screenshot-image",
    style: { display: "none" },
  });
  const createButton = button("创建 browser-python 沙箱", () => createBrowserSandbox(), "ghost");
  let activeJob = "";
  let pollTimer = null;

  function selectedSandbox() {
    return (getState().sandboxes || []).find((item) => item.id === picker.value) || null;
  }

  function updateCapability() {
    const item = selectedSandbox();
    const capabilities = (item && item.capabilities) || [];
    const hasBrowser = capabilities.includes("browser");
    if (!item) {
      capabilityHint.className = "hint";
      capabilityHint.textContent = "没有可用沙箱";
      runButton.disabled = true;
      screenshotButton.disabled = true;
      createButton.style.display = "";
      return;
    }
    capabilityHint.className = hasBrowser ? "hint" : "error-text";
    capabilityHint.textContent = hasBrowser
      ? `当前 ${item.profile} · ${capabilities.join(", ") || "无能力"}`
      : `当前 ${item.profile} 没有 browser 能力，命令会报 agent-browser binary not found；请选择 browser-python 沙箱或点击右侧创建。`;
    runButton.disabled = !hasBrowser;
    screenshotButton.disabled = !hasBrowser;
    createButton.style.display = hasBrowser ? "none" : "";
  }

  async function captureScreenshot() {
    const sandboxId = picker.value;
    if (!sandboxId) {
      ctx.ui.toast("请先选择沙箱", "error");
      return;
    }
    const item = selectedSandbox();
    if (item && !(item.capabilities || []).includes("browser")) {
      ctx.ui.toast("当前沙箱没有 browser 能力，请选择 browser-python 沙箱", "error");
      return;
    }
    const original = screenshotButton.textContent;
    screenshotButton.disabled = true;
    screenshotButton.textContent = "截图中…";
    screenshotMeta.textContent = "正在截图…";
    try {
      const result = await ctx.api.post("exec/screenshot", {
        sandbox_id: sandboxId,
        timeout: Number(timeout.value || 30),
      });
      screenshotImage.src = result.data_url;
      screenshotImage.style.display = "block";
      screenshotMeta.textContent = `${result.filename} · ${fmtBytes(result.size)}`;
    } catch (error) {
      screenshotImage.style.display = "none";
      screenshotMeta.textContent = "截图失败";
      ctx.ui.toast(error.message, "error");
    } finally {
      screenshotButton.disabled = false;
      screenshotButton.textContent = original;
    }
  }

  async function createBrowserSandbox() {
    createButton.disabled = true;
    const original = createButton.textContent;
    createButton.textContent = "创建中…";
    try {
      const created = await ctx.api.post("sandboxes", {
        profile: "browser-python",
        ttl: 3600,
        alias: "浏览器环境",
        wait: 90,
      });
      setSandboxId(created.id);
      await picker.refresh(true);
      picker.value = created.id;
      setSandboxId(created.id);
      updateCapability();
      ctx.ui.toast(`已创建 ${created.id}（${created.status}）`, "ok");
    } catch (error) {
      ctx.ui.toast(error.message, "error");
    } finally {
      createButton.disabled = false;
      createButton.textContent = original;
    }
  }

  picker.addEventListener("change", updateCapability);

  mode.addEventListener("change", () => {
    editor.value =
      mode.value === "batch" ? "goto https://example.com\nscreenshot" : "goto https://example.com";
  });

  async function poll(jobId) {
    if (pollTimer) clearTimeout(pollTimer);
    try {
      const job = await ctx.api.get(`jobs/${jobId}`);
      jobMeta.textContent = `${job.kind} · ${job.status} · ${fmtDuration(job.duration_ms)} · ${job.id}`;
      if (job.status === "pending" || job.status === "running") {
        pollTimer = setTimeout(() => poll(jobId), POLL_MS);
        return;
      }
      if (job.error) {
        output.textContent = `错误 [${job.error.code}]\n${job.error.message}`;
        return;
      }
      const result = job.result || {};
      const header = [
        result.success ? "✓ success" : "✗ failed",
        result.exit_code !== undefined ? `exit_code=${result.exit_code}` : null,
        result.total_steps ? `steps ${result.completed_steps}/${result.total_steps}` : null,
        result.truncated ? "输出已截断" : null,
      ]
        .filter(Boolean)
        .join(" · ");
      output.textContent = `${header}\n\n${result.output || "(无输出)"}`;
    } catch (error) {
      output.textContent = error.message;
    }
  }

  async function run() {
    const sandboxId = picker.value;
    if (!sandboxId) {
      ctx.ui.toast("请先选择沙箱", "error");
      return;
    }
    const item = selectedSandbox();
    if (item && !(item.capabilities || []).includes("browser")) {
      ctx.ui.toast("当前沙箱没有 browser 能力，请选择 browser-python 沙箱", "error");
      return;
    }
    const payload = {
      sandbox_id: sandboxId,
      timeout: Number(timeout.value || 60),
      description: description.value.trim() || undefined,
    };
    output.textContent = "已提交，等待结果…";
    jobMeta.textContent = "";
    try {
      let job;
      if (mode.value === "batch") {
        payload.commands = editor.value
          .split("\n")
          .map((line) => line.trim())
          .filter(Boolean);
        if (!payload.commands.length) {
          ctx.ui.toast("至少填一条命令", "error");
          return;
        }
        job = await ctx.api.post("exec/browser-batch", payload);
      } else {
        payload.cmd = editor.value.trim();
        if (!payload.cmd) {
          ctx.ui.toast("请填写浏览器命令", "error");
          return;
        }
        job = await ctx.api.post("exec/browser", payload);
      }
      activeJob = job.id;
      jobMeta.textContent = `已提交 ${job.id}`;
      poll(job.id);
    } catch (error) {
      output.textContent = error.message;
    }
  }

  if (ctx.events) {
    ctx.onCleanup(
      ctx.events.on((event) => {
        if (event.type !== "job" || !activeJob) return;
        if (event.job.id !== activeJob) return;
        clearTimeout(pollTimer);
        poll(activeJob);
      }),
    );
  }
  ctx.onCleanup(() => {
    if (pollTimer) clearTimeout(pollTimer);
  });

  root.append(
    el(
      "div",
      { class: "tab-header" },
      el("h2", {}, "浏览器"),
      picker,
      el("div", { class: "spacer" }),
      createButton,
    ),
  );
  root.append(capabilityHint);

  root.append(
    el(
      "div",
      { class: "card" },
      el(
        "div",
        { class: "row" },
        field("模式", mode),
        field("超时（秒）", timeout),
        field("描述", description),
      ),
      el("div", { style: { marginTop: "10px" } }, editor),
      el("div", { class: "row", style: { marginTop: "10px" } }, runButton, screenshotButton, jobMeta),
    ),
  );
  root.append(output);
  root.append(
    el(
      "div",
      { class: "card" },
      el("h3", {}, "截图"),
      screenshotMeta,
      screenshotImage,
    ),
  );
  root.append(
    el(
      "div",
      { class: "hint" },
      "浏览器命令由 Bay 转发给沙箱内的 browser 组件执行；批量模式会把多条命令合成一条执行历史记录。",
    ),
  );
  updateCapability();
}
