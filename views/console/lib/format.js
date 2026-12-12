export function fmtBytes(value) {
  const size = Number(value || 0);
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  if (size < 1024 * 1024 * 1024) return `${(size / 1024 / 1024).toFixed(1)} MB`;
  return `${(size / 1024 / 1024 / 1024).toFixed(1)} GB`;
}

export function fmtDuration(ms) {
  if (ms === null || ms === undefined) return "-";
  const value = Number(ms);
  if (value < 1000) return `${value}ms`;
  if (value < 60_000) return `${(value / 1000).toFixed(1)}s`;
  const minutes = Math.floor(value / 60_000);
  const seconds = Math.round((value % 60_000) / 1000);
  return `${minutes}m ${seconds}s`;
}

export function fmtCountdown(seconds) {
  if (seconds === null || seconds === undefined) return "∞";
  const value = Number(seconds);
  if (value <= 0) return "0s";
  if (value < 60) return `${value}s`;
  if (value < 3600) return `${Math.floor(value / 60)}m ${value % 60}s`;
  const hours = Math.floor(value / 3600);
  const minutes = Math.floor((value % 3600) / 60);
  return `${hours}h ${minutes}m`;
}

export function fmtTime(iso) {
  if (!iso) return "-";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString();
}

export function parseSession(umo) {
  const text = String(umo || "");
  const parts = text.split(":");
  return {
    platform: parts[0] || "unknown",
    messageType: parts[1] || "unknown",
    sessionId: parts.slice(2).join(":") || text,
  };
}

const PLATFORM_LABELS = [
  ["weixin", "微信"],
  ["wechat", "微信"],
  ["aiocqhttp", "QQ"],
  ["qq_official", "QQ官方"],
  ["telegram", "Telegram"],
  ["lark", "飞书"],
  ["dingtalk", "钉钉"],
  ["discord", "Discord"],
  ["slack", "Slack"],
  ["webchat", "WebChat"],
];

const TYPE_LABELS = {
  FriendMessage: "私聊",
  GroupMessage: "群聊",
  GuildMessage: "频道",
};

export function platformLabel(platform) {
  const value = String(platform || "").toLowerCase();
  for (const [prefix, label] of PLATFORM_LABELS) {
    if (value.startsWith(prefix)) return label;
  }
  return platform || "unknown";
}

export function typeLabel(messageType) {
  return TYPE_LABELS[messageType] || messageType || "unknown";
}

export function shortSession(umo, tailLength = 10) {
  const { platform, sessionId } = parseSession(umo);
  if (!sessionId) return platform;
  const tail = sessionId.length > tailLength ? `…${sessionId.slice(-tailLength)}` : sessionId;
  const type = typeLabel(parseSession(umo).messageType);
  return `${platformLabel(platform)} · ${type} · ${tail}`;
}
