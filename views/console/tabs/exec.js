import { button, el, empty, field, table } from "../lib/dom.js";
import { fmtDuration, fmtTime, shortSession } from "../lib/format.js";
import { sandboxPicker } from "../lib/picker.js";

const POLL_MS = 800;

export async function render(root, ctx) {
  const picker = await sandboxPicker(ctx.api, { onChange: () => loadHistory() });
  const mode = el(
    "select",
    {},
    el("option", { value: "python" }, "Python"),
    el("option", { value: "shell" }, "Shell"),
  );
  const timeout = el("input", { type: "number", min: "1", max: "300", value: "30" });
  const description = el("input", { type: "text", placeholder: "可选：这次执行做了什么" });
  const tags = el("input", { type: "text", placeholder: "可选：tag1,tag2" });
  const editor = el("textarea", { rows: "10", spellcheck: "false" }, "print('hello from shipyard neo')");
  const output = el("div", { class: "console" }, "尚未执行。");
  const jobMeta = el("div", { class: "hint" });
  const historyBody = el("div", { class: "card" });
  const historyType = el(
    "select",
    {},
    el("option", { value: "" }, "全部类型"),
    el("option", { value: "python" }, "Python"),
    el("option", { value: "shell" }, "Shell"),
  );
  const historySource = el(
    "select",
    {},
    el("option", { value: "" }, "全部来源"),
    el("option", { value: "agent", title: "未打标的执行：Agent 工具调用、技能同步等" }, "Agent/其它"),
    el("option", { value: "manager" }, "管理台"),
    el("option", { value: "chat" }, "聊天命令"),
  );
  let historySession = null;

  let pollTimer = null;
  let activeJob = "";
  let historyTimer = null;

  historyType.addEventListener("change", () => loadHistory());
  historySource.addEventListener("change", () => loadHistory());

  mode.addEventListener("change", () => {
    editor.value = mode.value === "python" ? "print('hello from shipyard neo')" : "ls -la";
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
        result.execution_id ? `execution_id=${result.execution_id}` : null,
        result.truncated ? "输出已截断" : null,
      ]
        .filter(Boolean)
        .join(" · ");
      const body = [result.output || "", result.error ? `\n[stderr]\n${result.error}` : ""].join("");
      output.textContent = `${header}\n\n${body || "(无输出)"}`;
      loadHistory();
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
    output.textContent = "已提交，等待结果…";
    jobMeta.textContent = "";
    try {
      const path = mode.value === "python" ? "exec/python" : "exec/shell";
      const payload = {
        sandbox_id: sandboxId,
        timeout: Number(timeout.value || 30),
        description: description.value.trim() || undefined,
        tags: tags.value.trim() || undefined,
      };
      if (mode.value === "python") payload.code = editor.value;
      else payload.command = editor.value;
      const job = await ctx.api.post(path, payload);
      activeJob = job.id;
      jobMeta.textContent = `已提交 ${job.id}`;
      poll(job.id);
    } catch (error) {
      output.textContent = error.message;
    }
  }

  const SOURCE_LABELS = { agent: "Agent/其它", manager: "管理台", chat: "聊天命令" };

  async function loadHistory() {
    const sandboxId = picker.value;
    if (!sandboxId) {
      historyBody.replaceChildren(empty("选择沙箱后显示执行历史。"));
      return;
    }
    try {
      const params = { sandbox_id: sandboxId, limit: 50 };
      if (historyType.value) params.exec_type = historyType.value;
      if (historySource.value) params.source = historySource.value;
      if (historySession) params.session_id = historySession;
      const data = await ctx.api.get("history", params);
      const entries = data.entries || [];
      historyBody.replaceChildren(
        el(
          "div",
          { class: "card-head" },
          el("h3", {}, `执行历史（${data.total}）`),
          historyType,
          historySource,
          historySource.value === "agent"
            ? el("span", { class: "hint" }, "未打标：Agent 工具调用 / 技能同步等")
            : null,
          historySession
            ? el(
                "span",
                { class: "badge" },
                `会话 ${shortSession(historySession)}`,
                button("×", () => {
                  historySession = null;
                  loadHistory();
                }, "tiny ghost"),
              )
            : null,
          el("div", { class: "spacer" }),
          button("刷新", () => loadHistory(), "tiny ghost"),
        ),
        entries.length
          ? table(
              ["时间", "来源", "类型", "会话", "命令", "结果", "耗时", ""],
              entries.map((entry) =>
                el(
                  "tr",
                  {},
                  el("td", { class: "hint" }, fmtTime(entry.created_at)),
                  el("td", {}, SOURCE_LABELS[entry.source] || entry.source || "-"),
                  el("td", {}, entry.exec_type),
                  el(
                    "td",
                    { class: "hint" },
                    entry.session_id
                      ? el(
                          "button",
                          {
                            class: "ghost tiny",
                            title: entry.session_id,
                            onclick: () => {
                              historySession = entry.session_id;
                              loadHistory();
                            },
                          },
                          shortSession(entry.session_id),
                        )
                      : "-",
                  ),
                  el(
                    "td",
                    { class: "hint session-cell", title: entry.code || "" },
                    (entry.code || "").slice(0, 80) || "-",
                  ),
                  el("td", {}, entry.success ? "成功" : "失败"),
                  el("td", {}, fmtDuration(entry.duration_ms)),
                  el(
                    "td",
                    {},
                    button("查看", () => showEntry(sandboxId, entry), "tiny ghost"),
                  ),
                ),
              ),
            )
          : empty(historySession ? "这个会话还没有执行记录。" : "还没有执行记录。"),
      );
    } catch (error) {
      historyBody.replaceChildren(el("div", { class: "error-text" }, error.message));
    }
  }

  function showEntry(sandboxId, entry) {
    const drawer = ctx.ui.drawer(`执行 ${entry.id}`, el("div", { class: "empty" }, "加载中…"));
    ctx.api
      .get(`sandboxes/${sandboxId}/history/${entry.id}`)
      .then((detail) => {
        const notes = el("textarea", { rows: "3" }, detail.notes || "");
        drawer.setContent(
          el(
            "div",
            { class: "tab" },
            el(
              "div",
              { class: "hint" },
              `${detail.exec_type} · ${detail.success ? "成功" : "失败"} · ${fmtDuration(detail.duration_ms)} · ${fmtTime(detail.created_at)}`,
            ),
            el("div", { class: "console" }, detail.code || "(无代码)"),
            el("div", { class: "console" }, detail.output || "(无输出)"),
            detail.error ? el("div", { class: "console" }, detail.error) : null,
            field("备注", notes),
            el(
              "div",
              { class: "row" },
              button(
                "保存备注",
                async () => {
                  try {
                    await ctx.api.post(`sandboxes/${sandboxId}/history/${entry.id}/annotate`, {
                      notes: notes.value,
                    });
                    ctx.ui.toast("备注已保存", "ok");
                    loadHistory();
                  } catch (error) {
                    ctx.ui.toast(error.message, "error");
                  }
                },
                "primary",
              ),
            ),
          ),
        );
      })
      .catch((error) => drawer.setContent(el("div", { class: "error-text" }, error.message)));
  }

  if (ctx.events) {
    ctx.onCleanup(
      ctx.events.on((event) => {
        if (event.type === "job") {
          if (!activeJob || event.job.id !== activeJob) return;
          clearTimeout(pollTimer);
          poll(activeJob);
          return;
        }
        if (event.type === "audit") {
          const action = String((event.event && event.event.action) || "");
          // /sbsh and /sbpy run synchronously: no job exists, only an audit line.
          if (!action.startsWith("chat.")) return;
          if (event.event.target && event.event.target !== picker.value) return;
          clearTimeout(historyTimer);
          historyTimer = setTimeout(() => loadHistory(), 600);
        }
      }),
    );
  }
  ctx.onCleanup(() => clearTimeout(historyTimer));

  root.append(
    el(
      "div",
      { class: "tab-header" },
      el("h2", {}, "执行"),
      picker,
      el("div", { class: "spacer" }),
      button("刷新历史", () => loadHistory(), "ghost"),
    ),
  );

  root.append(
    el(
      "div",
      { class: "card" },
      el("div", { class: "row" }, field("语言", mode), field("超时（秒）", timeout), field("描述", description), field("标签", tags)),
      el("div", { style: { marginTop: "10px" } }, editor),
      el(
        "div",
        { class: "row", style: { marginTop: "10px" } },
        button("运行", () => run(), "primary"),
        jobMeta,
      ),
    ),
  );

  root.append(output);
  root.append(historyBody);
  await loadHistory();
}
