export function fmtCount(n) {
  const value = Number(n) || 0;
  if (value >= 10000) {
    const w = value / 10000;
    return `${w >= 100 ? Math.round(w) : w.toFixed(1).replace(/\.0$/, "")}w`;
  }
  return value.toLocaleString("en-US");
}

export function humanSize(bytes) {
  const b = Number(bytes) || 0;
  const units = ["B", "KB", "MB", "GB", "TB"];
  let value = b;
  let i = 0;
  while (value >= 1024 && i < units.length - 1) {
    value /= 1024;
    i += 1;
  }
  return `${value.toFixed(i ? 1 : 0)} ${units[i]}`;
}

export function fmtDate(day) {
  if (!day || day === "未知") return "未知日期";
  const [y, m, d] = day.split("-");
  const week = ["日", "一", "二", "三", "四", "五", "六"];
  const date = new Date(`${y}-${m}-${d}T00:00:00`);
  const w = Number.isNaN(date.getTime()) ? "" : ` · 周${week[date.getDay()]}`;
  return `${y} 年 ${+m} 月 ${+d} 日${w}`;
}

export function basename(p) {
  return String(p || "").split(/[\\/]/).pop();
}

export function fmtDuration(seconds) {
  const total = Math.round(Number(seconds) || 0);
  if (!total) return "";
  const m = Math.floor(total / 60);
  const s = total % 60;
  return `${m}:${String(s).padStart(2, "0")}`;
}

export function escapeHtml(text) {
  return String(text ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

export function highlight(text, q) {
  const raw = String(text ?? "");
  const needle = String(q || "").trim();
  if (!needle) return escapeHtml(raw);
  const lower = raw.toLowerCase();
  const target = needle.toLowerCase();
  let out = "";
  let i = 0;
  while (true) {
    const at = lower.indexOf(target, i);
    if (at < 0) {
      out += escapeHtml(raw.slice(i));
      break;
    }
    out += escapeHtml(raw.slice(i, at));
    out += `<mark>${escapeHtml(raw.slice(at, at + target.length))}</mark>`;
    i = at + target.length;
  }
  return out;
}

export const HUE_NAMES = ["红", "橙", "黄", "绿", "青", "蓝", "紫", "粉", "棕", "黑", "白", "灰"];

export const ALBUM_COLORS = [
  { value: "#4c9aff", text: "蓝" },
  { value: "#6ab8ff", text: "天蓝" },
  { value: "#3fb3b3", text: "青" },
  { value: "#2fd0c9", text: "薄荷" },
  { value: "#6ad39a", text: "绿" },
  { value: "#9ad14b", text: "草绿" },
  { value: "#f5b942", text: "黄" },
  { value: "#f08a3c", text: "橙" },
  { value: "#e8873a", text: "琥珀" },
  { value: "#e35d6a", text: "红" },
  { value: "#f06a9a", text: "粉" },
  { value: "#f78fb3", text: "樱粉" },
  { value: "#b47cff", text: "紫" },
  { value: "#8a7cff", text: "靛" },
  { value: "#6f7bff", text: "蓝紫" },
  { value: "#c9a227", text: "金" },
  { value: "#8b5a2b", text: "棕" },
  { value: "#a0a8b8", text: "灰" },
  { value: "#7a8494", text: "深灰" },
  { value: "#2b2f3a", text: "黑" },
];

export const ICON_CHOICES = [
  "✈", "✦", "▣", "☺", "▢", "◇", "★", "☆", "♥", "♡",
  "♪", "♫", "☀", "☾", "⚑", "✎", "✿", "❀", "☘", "⌂",
  "✂", "☕", "✉", "☎", "⚙", "⏱", "⌛", "✚", "❄", "☂",
  "♨", "⚡", "☯", "☮", "⛰", "≈", "▤", "▥", "▦", "▧",
  "▨", "▩", "◈", "◉", "◎", "●", "○", "■", "□", "▲",
  "△", "▼", "▽", "◆", "◐", "▶", "◀", "☐", "☑", "☰",
];
