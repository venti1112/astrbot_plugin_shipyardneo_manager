import { button, el, empty, table } from "../lib/dom.js";
import { fmtBytes } from "../lib/format.js";
import { sandboxPicker } from "../lib/picker.js";

const ROOT = ".";

const BINARY_EXTENSIONS = new Set([
  "png", "jpg", "jpeg", "gif", "webp", "bmp", "ico", "psd", "tiff",
  "pdf", "zip", "gz", "tgz", "tar", "7z", "rar", "xz", "bz2",
  "bin", "so", "dll", "exe", "pyc", "wasm", "class", "jar",
  "woff", "woff2", "ttf", "otf", "eot", "mp3", "mp4", "wav", "ogg",
  "mov", "avi", "webm", "flac", "m4a",
  "docx", "xlsx", "pptx", "sqlite", "db",
]);

function extensionOf(name) {
  const dot = String(name || "").lastIndexOf(".");
  return dot < 0 ? "" : String(name).slice(dot + 1).toLowerCase();
}

function parentOf(path) {
  if (!path || path === ROOT) return ROOT;
  const parts = path.split("/");
  parts.pop();
  return parts.length ? parts.join("/") : ROOT;
}

function saveBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60000);
}

async function downloadWorkspaceFile(ctx, sandboxId, path, name) {
  let primaryError = null;
  try {
    const payload = await ctx.api.get("files/download-data", {
      sandbox_id: sandboxId,
      path,
    });
    // The bridge unwraps a top-level `data` key, so accept a bare string too.
    const encoded =
      typeof payload === "string" ? payload : payload.content || payload.data || "";
    const binary = atob(encoded);
    const bytes = new Uint8Array(binary.length);
    for (let index = 0; index < binary.length; index += 1) {
      bytes[index] = binary.charCodeAt(index);
    }
    const expected = payload && typeof payload === "object" ? payload.size : 0;
    if (!bytes.length || (expected && bytes.length !== expected)) {
      throw new Error("下载数据不完整");
    }
    saveBlob(
      new Blob([bytes], {
        type: (payload && payload.content_type) || "application/octet-stream",
      }),
      name || (payload && payload.filename) || "download.bin",
    );
    return;
  } catch (error) {
    // Large files exceed the base64 cap; keep the reason for the final report.
    primaryError = error;
  }
  try {
    await ctx.api.download(
      "files/download",
      { sandbox_id: sandboxId, path, inline: 1 },
      name,
    );
  } catch (error) {
    ctx.ui.toast((primaryError && primaryError.message) || error.message, "error");
  }
}

const UPLOAD_CHUNK_BYTES = 8 * 1024 * 1024;

async function uploadWorkspaceFile(ctx, token, file) {
  const total = Math.ceil(file.size / UPLOAD_CHUNK_BYTES);
  if (total <= 1) {
    await ctx.api.upload(`files/upload/${token}`, file);
    return;
  }
  // The dashboard rejects request bodies above 128 MiB, so large files are
  // sliced into parts and merged by the plugin.
  for (let index = 0; index < total; index += 1) {
    const start = index * UPLOAD_CHUNK_BYTES;
    const part = file.slice(start, start + UPLOAD_CHUNK_BYTES);
    const chunk = new File([part], file.name, {
      type: file.type || "application/octet-stream",
    });
    await ctx.api.upload(`files/upload-chunk/${token}/${index}/${total}`, chunk);
  }
}

export async function render(root, ctx) {
  let current = ROOT;
  let editor = null;

  const picker = await sandboxPicker(ctx.api, { onChange: () => loadDir(ROOT) });
  const crumbs = el("div", { class: "crumbs" });
  const listing = el("div", { class: "card" });
  const fileInput = el("input", { type: "file", style: { display: "none" } });

  // ------------------------------------------------------------------
  // Directory listing
  // ------------------------------------------------------------------

  async function loadDir(path) {
    current = path;
    const sandboxId = picker.value;
    renderCrumbs();
    if (!sandboxId) {
      listing.replaceChildren(empty("先在「沙箱」页创建或选择一个沙箱。"));
      return;
    }
    listing.replaceChildren(el("div", { class: "empty" }, "加载中…"));
    try {
      const data = await ctx.api.get("files", { sandbox_id: sandboxId, path });
      const entries = data.entries || [];
      const rows = entries.map((entry) =>
        el(
          "tr",
          {},
          el(
            "td",
            {},
            entry.type === "directory"
              ? button(entry.name, () => loadDir(entry.path), "ghost tiny")
              : button(entry.name, () => openFile(entry), "ghost tiny"),
            entry.type === "directory" ? el("span", { class: "hint" }, " /") : null,
          ),
          el("td", { class: "hint" }, entry.type === "directory" ? "目录" : fmtBytes(entry.size)),
          el("td", { class: "hint" }, entry.path),
          el(
            "td",
            {},
            el(
              "div",
              { class: "row" },
              entry.type === "directory"
                ? null
                : button("编辑", () => openFile(entry), "tiny primary"),
              entry.type === "directory"
                ? null
                : button(
                    "下载",
                    () => downloadWorkspaceFile(ctx, sandboxId, entry.path, entry.name),
                    "tiny ghost",
                  ),
              button("重命名", () => renameEntry(entry), "tiny ghost"),
              button("删除", () => deleteEntry(entry), "tiny danger"),
            ),
          ),
        ),
      );
      listing.replaceChildren(
        rows.length ? table(["名称", "大小", "路径", "操作"], rows) : empty("目录为空。"),
      );
    } catch (error) {
      listing.replaceChildren(el("div", { class: "error-text" }, error.message));
    }
  }

  function renderCrumbs() {
    crumbs.replaceChildren(
      el("span", { class: "hint" }, "路径"),
      el("button", { class: "ghost tiny", onclick: () => loadDir(ROOT) }, "/workspace"),
    );
    if (current === ROOT) return;
    const parts = current.split("/");
    parts.forEach((part, index) => {
      const path = parts.slice(0, index + 1).join("/");
      crumbs.append(
        el("span", { class: "hint" }, "/"),
        el("button", { class: "ghost tiny", onclick: () => loadDir(path) }, part),
      );
    });
  }

  // ------------------------------------------------------------------
  // Modal editor
  // ------------------------------------------------------------------

  function closeEditor(force = false) {
    if (!editor) return;
    if (!force && editor.textarea.value !== editor.original) {
      ctx.ui
        .confirm({
          title: "放弃未保存的修改？",
          message: `${editor.path} 有改动尚未保存。`,
          confirmLabel: "放弃",
          danger: true,
        })
        .then((ok) => {
          if (ok) closeEditor(true);
        });
      return;
    }
    editor.overlay.remove();
    document.removeEventListener("keydown", editor.onKey);
    editor = null;
  }

  function downloadEntry(path, name) {
    return downloadWorkspaceFile(
      ctx,
      picker.value,
      path,
      name || String(path).split("/").pop(),
    );
  }

  async function openFile(entry) {
    const sandboxId = picker.value;
    if (!sandboxId) {
      ctx.ui.toast("请先选择沙箱", "error");
      return;
    }
    if (BINARY_EXTENSIONS.has(extensionOf(entry.name || entry.path))) {
      const wantsDownload = await ctx.ui.confirm({
        title: "该文件无法文本编辑",
        message: `${entry.name || entry.path} 看起来是二进制文件（图片/压缩包/Office 文档等），请下载后用本地工具打开。`,
        confirmLabel: "下载",
        danger: false,
      });
      if (wantsDownload) downloadEntry(entry.path, entry.name);
      return;
    }
    try {
      const file = await ctx.api.get("files/content", {
        sandbox_id: sandboxId,
        path: entry.path,
      });
      closeEditor(true);

      const textarea = el("textarea", { class: "editor-text", spellcheck: "false" }, file.content);
      const meta = el("div", { class: "hint" }, `${file.path} · ${fmtBytes(file.size)}`);
      let savedContent = file.content;

      async function save() {
        try {
          const saved = await ctx.api.post("files/content", {
            sandbox_id: sandboxId,
            path: file.path,
            content: textarea.value,
            etag: file.etag,
          });
          file.etag = saved.etag;
          savedContent = textarea.value;
          editor.original = savedContent;
          meta.textContent = `${saved.path} · ${fmtBytes(saved.size)}`;
          ctx.ui.toast("已保存", "ok");
          loadDir(parentOf(file.path));
        } catch (error) {
          ctx.ui.toast(error.message, "error");
        }
      }

      const onKey = (event) => {
        if (event.key === "Escape") {
          event.preventDefault();
          closeEditor();
        }
        if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
          event.preventDefault();
          save();
        }
      };

      const overlay = el(
        "div",
        { class: "modal" },
        el(
          "div",
          { class: "modal-panel editor" },
          el(
            "div",
            { class: "card-head" },
            el("h3", {}, file.path),
            el("div", { class: "spacer" }),
            button("下载", () => downloadEntry(file.path), "ghost"),
            button("关闭", () => closeEditor(), "ghost"),
            button("保存", () => save(), "primary"),
          ),
          textarea,
          meta,
        ),
      );

      editor = { overlay, textarea, original: savedContent, path: file.path, onKey };
      overlay.addEventListener("click", (event) => {
        if (event.target === overlay) closeEditor();
      });
      document.addEventListener("keydown", onKey);
      document.body.append(overlay);
      textarea.focus();
    } catch (error) {
      ctx.ui.toast(error.message, "error");
    }
  }

  // ------------------------------------------------------------------
  // Mutations
  // ------------------------------------------------------------------

  async function createEntry(kind) {
    const label = kind === "directory" ? "新建文件夹" : "新建文件";
    const name = await ctx.ui.prompt({
      title: label,
      message: `将创建在 /workspace/${current === ROOT ? "" : current + "/"}`,
      placeholder: kind === "directory" ? "例如 data" : "例如 notes.md",
    });
    if (!name) return;
    const path = current === ROOT ? name : `${current}/${name}`;
    try {
      await ctx.api.post("files/create", { sandbox_id: picker.value, path, kind });
      ctx.ui.toast(`已创建 ${path}`, "ok");
      loadDir(current);
      if (kind === "file") openFile({ path, type: "file", name });
    } catch (error) {
      ctx.ui.toast(error.message, "error");
    }
  }

  async function renameEntry(entry) {
    const name = await ctx.ui.prompt({
      title: `重命名 ${entry.path}`,
      message: "只填新的名称（不含目录）；如需移动，请填写相对路径。",
      defaultValue: entry.name,
    });
    if (!name || name === entry.name) return;
    const parent = parentOf(entry.path);
    const target = parent === ROOT ? name : `${parent}/${name}`;
    try {
      await ctx.api.post("files/rename", {
        sandbox_id: picker.value,
        from: entry.path,
        to: target,
      });
      ctx.ui.toast(`已重命名为 ${target}`, "ok");
      if (editor && editor.path === entry.path) closeEditor(true);
      loadDir(current);
    } catch (error) {
      ctx.ui.toast(error.message, "error");
    }
  }

  async function deleteEntry(entry) {
    const ok = await ctx.ui.confirm({
      title: "删除条目",
      message:
        entry.type === "directory"
          ? `将从工作区删除 ${entry.path} 及其内容。`
          : `将从工作区删除 ${entry.path}。`,
      confirmLabel: "删除",
    });
    if (!ok) return;
    try {
      await ctx.api.post("files/delete", { sandbox_id: picker.value, path: entry.path });
      ctx.ui.toast("已删除", "ok");
      if (editor && (editor.path === entry.path || editor.path.startsWith(`${entry.path}/`))) {
        closeEditor(true);
      }
      loadDir(current);
    } catch (error) {
      ctx.ui.toast(error.message, "error");
    }
  }

  fileInput.addEventListener("change", async () => {
    const file = fileInput.files && fileInput.files[0];
    fileInput.value = "";
    if (!file) return;
    const sandboxId = picker.value;
    if (!sandboxId) {
      ctx.ui.toast("请先选择沙箱", "error");
      return;
    }
    try {
      const intent = await ctx.api.post("files/upload-intent", {
        sandbox_id: sandboxId,
        directory: current,
        filename: file.name,
      });
      await uploadWorkspaceFile(ctx, intent.token, file);
      ctx.ui.toast(`已上传 ${file.name}`, "ok");
      loadDir(current);
    } catch (error) {
      ctx.ui.toast(error.message, "error");
    }
  });

  root.append(
    el(
      "div",
      { class: "tab-header" },
      el("h2", {}, "工作区"),
      picker,
      el("div", { class: "spacer" }),
      button("新建文件", () => createEntry("file"), "ghost"),
      button("新建文件夹", () => createEntry("directory"), "ghost"),
      button("上传", () => fileInput.click(), "primary"),
      button("刷新", () => loadDir(current), "ghost"),
    ),
  );
  root.append(fileInput, crumbs);
  root.append(listing);
  await loadDir(ROOT);
}
