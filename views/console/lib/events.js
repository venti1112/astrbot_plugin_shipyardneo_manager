// Thin wrapper over the bridge SSE subscription with auto-reconnect.

export function createEventHub(bridge) {
  const handlers = new Set();
  let subscription = null;
  let stopped = true;
  let timer = null;

  function emit(item) {
    for (const handler of handlers) {
      try {
        handler(item);
      } catch (error) {
        // A broken subscriber must not stop the others.
      }
    }
  }

  function schedule() {
    if (stopped) return;
    clearTimeout(timer);
    timer = setTimeout(connect, 3000);
  }

  async function connect() {
    if (stopped || subscription) return;
    try {
      subscription = await bridge.subscribeSSE(
        "events",
        {
          onMessage: (message) => {
            let payload = message.parsed;
            if (typeof payload === "string") {
              try {
                payload = JSON.parse(payload);
              } catch {
                return;
              }
            }
            for (const item of (payload && payload.events) || []) emit(item);
          },
          onError: () => {
            subscription = null;
            schedule();
          },
          onClose: () => {
            subscription = null;
            schedule();
          },
        },
        {},
      );
    } catch (error) {
      subscription = null;
      schedule();
    }
  }

  return {
    start() {
      stopped = false;
      connect();
    },
    stop() {
      stopped = true;
      clearTimeout(timer);
      if (subscription && typeof bridge.unsubscribeSSE === "function") {
        bridge.unsubscribeSSE(subscription).catch(() => {});
      }
      subscription = null;
    },
    on(handler) {
      handlers.add(handler);
      return () => handlers.delete(handler);
    },
  };
}
