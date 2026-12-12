// The view runs inside a sandboxed iframe without allow-same-origin, so
// sessionStorage / localStorage throw SecurityError. Keep state in memory.
const state = {
  sandboxId: "",
  sandboxes: [],
};

export function getState() {
  return state;
}

export function setSandboxId(id) {
  state.sandboxId = id || "";
}

export function setSandboxes(items) {
  state.sandboxes = items || [];
  if (state.sandboxes.length && !state.sandboxes.some((item) => item.id === state.sandboxId)) {
    setSandboxId(state.sandboxes[0].id);
  }
}

export async function loadSandboxes(api, { force = false } = {}) {
  if (!force && state.sandboxes.length) return state.sandboxes;
  const data = await api.get("sandboxes", { limit: 200 });
  setSandboxes(data.items || []);
  return state.sandboxes;
}
