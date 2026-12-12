function normalizeError(error) {
  if (error instanceof Error) return error;
  if (typeof error === "string") return new Error(error);
  return new Error("请求失败");
}

const BUSY_DELAY_MS = 250;
const BUSY_MIN_MS = 350;

export function createApi(bridge, { onBusy } = {}) {
  let pending = 0;
  let showTimer = null;
  let hideTimer = null;
  let visible = false;

  function setVisible(next) {
    if (visible === next) return;
    visible = next;
    if (onBusy) onBusy(next);
  }

  function begin() {
    pending += 1;
    if (hideTimer) {
      clearTimeout(hideTimer);
      hideTimer = null;
    }
    if (visible || showTimer) return;
    showTimer = setTimeout(() => {
      showTimer = null;
      if (pending > 0) setVisible(true);
    }, BUSY_DELAY_MS);
  }

  function end() {
    pending = Math.max(0, pending - 1);
    if (pending > 0) return;
    if (showTimer) {
      clearTimeout(showTimer);
      showTimer = null;
    }
    if (!visible) return;
    hideTimer = setTimeout(() => {
      hideTimer = null;
      if (pending === 0) setVisible(false);
    }, BUSY_MIN_MS);
  }

  const track = async (run) => {
    begin();
    try {
      return await run();
    } finally {
      end();
    }
  };

  const call = (method, ...args) =>
    track(async () => {
      try {
        return await bridge[method](...args);
      } catch (error) {
        throw normalizeError(error);
      }
    });

  return {
    get: (path, params) => call("apiGet", path, params),
    post: (path, body) => call("apiPost", path, body === undefined ? {} : body),
    upload: (path, file) => call("upload", path, file),
    download: (path, params, filename) =>
      track(async () => {
        try {
          return await bridge.download(path, params, filename);
        } catch (error) {
          throw normalizeError(error);
        }
      }),
  };
}
