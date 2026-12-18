import { reactive } from "vue";
import { api } from "./api";

export const state = reactive({
  view: "gallery",
  albumId: null,
  albumName: "",
  folderPath: "",
  q: "",
  sort: "taken_desc",
  folderSort: "name_asc",
  layout: "timeline",
  mode: "album",
  albumOrder: "taken",
  searchScope: "",
  albumOrders: { timeline: "taken", grid: "taken", masonry: "taken" },
  filters: {
    root: "",
    dir: "",
    format: "",
    camera: "",
    tag: "",
    album_id: "",
    date_from: "",
    date_to: "",
    favorite: false,
    min_stars: 0,
    hue: "",
    ratio: "",
    min_size: "",
    max_size: "",
  },
  roots: [],
  albums: [],
  tags: [],
  cameras: [],
  settings: {},
  selection: new Set(),
  photos: [],
  tabs: [],
  activeTabId: null,
  loading: false,
  error: "",
  toast: "",
  toastTimer: null,
  dialog: null,
  ctx: { open: false, x: 0, y: 0, items: [] },
  immersive: { open: false, items: [], index: 0 },
  detail: { open: false, items: [], index: 0 },
  wd14: { open: false, imageId: null, title: "", items: [], selected: [] },
  scan: { running: false, paused: false, phase: "idle", done: 0, total: 0, added: 0, removed: 0 },
  revision: 0,
  refreshTick: 0,
  lang: "zh",
  dupKind: "pixel",
  collapse: false,
  similarThreshold: 8,
  sideMini: false,
  dlgResolve: null,
  ruleEditor: { open: false, album: null },
  folderTree: {},
  folderOpen: new Set(),
  drawer: false,
});

/* ---------- 通用 UI ---------- */
export function toggleSidebar() {
  if (window.innerWidth <= 900) {
    state.drawer = !state.drawer;
    return;
  }
  state.sideMini = !state.sideMini;
  localStorage.setItem("iib.sidebar.mini", state.sideMini ? "1" : "0");
}

export function toast(text) {
  state.toast = text;
  clearTimeout(state.toastTimer);
  state.toastTimer = setTimeout(() => (state.toast = ""), 2200);
}

export function selectedPhotos() {
  return state.selection;
}

export function toggleSelect(id) {
  if (state.selection.has(id)) state.selection.delete(id);
  else state.selection.add(id);
}

export function applyTagPatch(photo, add = [], remove = []) {
  if (!photo) return;
  const removeSet = new Set(remove || []);
  const tags = (photo.tags || []).filter((name) => !removeSet.has(name));
  for (const name of add || []) {
    if (name && !tags.includes(name)) tags.push(name);
  }
  photo.tags = tags;
}

export function patchPhotoTags(ids, add = [], remove = []) {
  const wanted = new Set((ids || []).map(Number));
  const seen = new Set();
  const lists = [state.photos, state.detail?.items, state.immersive?.items];
  for (const list of lists) {
    for (const photo of list || []) {
      if (!photo || !wanted.has(Number(photo.id)) || seen.has(photo)) continue;
      seen.add(photo);
      applyTagPatch(photo, add, remove);
    }
  }
}

export function clearSelection() {
  state.selection.clear();
}

/* ---------- 对话框（替代 prompt/confirm） ---------- */
function closeDialog(result) {
  const resolve = state.dlgResolve;
  state.dlgResolve = null;
  state.dialog = null;
  if (resolve) resolve(result);
}

export function dialogOpen(config) {
  state.dialog = config;
  return new Promise((resolve) => {
    state.dlgResolve = resolve;
  });
}

export { closeDialog };

export async function uiPrompt(title, value = "", label = "", placeholder = "") {
  const result = await dialogOpen({
    kind: "prompt",
    title,
    label,
    value,
    placeholder,
    okText: "确定",
  });
  return result === null || result === undefined || result === true ? null : String(result);
}

export async function uiConfirm(title, message, options = {}) {
  const result = await dialogOpen({
    kind: "confirm",
    title,
    message,
    okText: options.okText || "确定",
    cancelText: options.cancelText || "取消",
    danger: Boolean(options.danger),
  });
  return result === true;
}

export async function uiChoose(title, items, emptyText = "没有可选项") {
  if (!items.length) {
    toast(emptyText);
    return null;
  }
  const result = await dialogOpen({ kind: "choose", title, items, okText: "" });
  if (result === null || result === undefined) return null;
  return Object.prototype.hasOwnProperty.call(result, "value") ? result.value : result;
}

export async function uiAlert(title, message, okText = "知道了") {
  await dialogOpen({ kind: "alert", title, message, okText });
  return true;
}

export async function uiForm(title, fields, okText = "保存") {
  const result = await dialogOpen({ kind: "form", title, fields, okText });
  return result && typeof result === "object" ? result : null;
}

export async function uiTagPicker(title, tags, selected = [], system = []) {
  const result = await dialogOpen({
    kind: "tags",
    title,
    tags: (tags || []).filter((t) => t.type === "custom"),
    selected: [...selected],
    system: [...system],
    okText: "应用",
  });
  if (!result) return null;
  if (Array.isArray(result)) return { names: result, removed: [] };
  return { names: result.names || [], removed: result.removed || [] };
}

/* ---------- 右键菜单 ---------- */
export function openCtx(x, y, items) {
  state.ctx = { open: true, x, y, items };
}

export function closeCtx() {
  state.ctx.open = false;
}

/* ---------- 视图标签页 ---------- */
const TABS_KEY = "iib.vue.tabs";

export function tabTitle(st) {
  if (st.q) return `搜索：${st.q}`;
  if (st.view === "album" && st.albumName) return st.albumName;
  if (st.view === "folders") return st.folderPath ? st.folderPath.split(/[\\/]/).pop() : "文件夹";
  const names = {
    timeline: "时间线",
    gallery: "全部相册",
    tags: "标签",
    dupes: "重复与相似",
    recycle: "回收站",
    stats: "统计",
    settings: "设置",
  };
  return names[st.view] || "图库";
}

export function currentTabState() {
  return {
    view: state.view,
    albumId: state.albumId,
    albumName: state.albumName,
    folderPath: state.folderPath,
    q: state.q,
    sort: state.sort,
    folderSort: state.folderSort,
    layout: state.layout,
    mode: state.mode,
    albumOrder: state.albumOrder,
    searchScope: state.searchScope,
    selection: [...state.selection],
    albumOrders: { ...state.albumOrders },
    filters: { ...state.filters },
  };
}

export function applyTabState(st) {
  state.view = st.view;
  state.albumId = st.albumId ?? null;
  state.albumName = st.albumName || "";
  state.folderPath = st.folderPath || "";
  state.q = st.q || "";
  state.sort = st.sort || "taken_desc";
  state.folderSort = st.folderSort || "name_asc";
  state.layout = st.layout || "timeline";
  state.mode = st.mode || "album";
  const ao = st.albumOrders || (st.albumOrder ? { timeline: st.albumOrder, grid: st.albumOrder, masonry: st.albumOrder } : null);
  if (ao) state.albumOrders = { ...state.albumOrders, ...ao };
  state.albumOrder = st.albumOrder || Object.values(state.albumOrders)[0] || "taken";
  state.searchScope = st.searchScope || "";
  state.filters = { ...state.filters, ...(st.filters || {}) };
  state.selection = new Set(st.selection || []);
}

export function saveTabs() {
  try {
    localStorage.setItem(
      TABS_KEY,
      JSON.stringify({
        active: state.activeTabId,
        tabs: state.tabs.map((t) => ({ id: t.id, title: t.title, state: t.state })),
      })
    );
  } catch (e) {
    /* ignore */
  }
}

export function syncActiveTab() {
  const tab = state.tabs.find((t) => t.id === state.activeTabId);
  if (!tab) return;
  const scrollTop = Number(tab.state?.scrollTop) || 0;
  tab.state = { ...currentTabState(), scrollTop };
  tab.data = { ...(tab.data || {}), photos: state.photos };
  tab.title = tabTitle(tab.state);
  saveTabs();
}

export function initTabs() {
  state.tabs = [];
  state.activeTabId = null;
  try {
    const saved = JSON.parse(localStorage.getItem(TABS_KEY) || "null");
    if (saved && Array.isArray(saved.tabs) && saved.tabs.length) {
      state.tabs = saved.tabs.map((t) => ({ ...t, mounted: false, data: {} }));
      state.activeTabId = saved.active && saved.tabs.some((t) => t.id === saved.active)
        ? saved.active
        : saved.tabs[0].id;
      const active = state.tabs.find((t) => t.id === state.activeTabId);
      active.mounted = true;
      applyTabState(active.state);
      state.photos = [];
      return;
    }
  } catch (e) {
    /* ignore */
  }
  const id = Date.now();
  const st = currentTabState();
  state.tabs = [{ id, title: tabTitle(st), state: st, mounted: true, data: { photos: [] } }];
  state.activeTabId = id;
}

export function newTab() {
  if (state.tabs.length >= 12) return toast("最多 12 个标签页");
  syncActiveTab();
  const id = Date.now();
  const st = currentTabState();
  state.tabs.push({ id, title: tabTitle(st), state: st, mounted: true, data: { photos: [] } });
  state.activeTabId = id;
  state.photos = [];
  saveTabs();
}

export function activateTab(id) {
  if (id === state.activeTabId) return;
  syncActiveTab();
  const tab = state.tabs.find((t) => t.id === id);
  if (tab) {
    tab.mounted = true;
    state.activeTabId = id;
    applyTabState(tab.state);
    state.photos = tab.data?.photos || [];
  } else {
    state.activeTabId = id;
  }
  saveTabs();
}

export function closeTab(id) {
  if (state.tabs.length <= 1) return;
  state.tabs = state.tabs.filter((t) => t.id !== id);
  if (state.activeTabId === id) {
    const next = state.tabs[0];
    next.mounted = true;
    state.activeTabId = next.id;
    applyTabState(next.state);
    state.photos = next.data?.photos || [];
  }
  saveTabs();
}

/* ---------- 导航 ---------- */
export function navigate(patch = {}, opts = {}) {
  if (opts.newTab) {
    if (state.tabs.length >= 12) return toast("最多 12 个标签页");
    syncActiveTab();
    if (patch.view && patch.q === undefined) patch = { ...patch, q: "", searchScope: "" };
    const st = { ...currentTabState(), ...patch };
    if (patch.filters) st.filters = { ...state.filters, ...patch.filters };
    const id = Date.now();
    state.tabs.push({ id, title: tabTitle(st), state: st, mounted: true, data: { photos: [] } });
    state.activeTabId = id;
    applyTabState(st);
    state.photos = [];
    saveTabs();
    return;
  }
  if (patch.view && patch.q === undefined) patch = { ...patch, q: "", searchScope: "" };
  Object.assign(state, patch);
  if (patch.filters) state.filters = { ...state.filters, ...patch.filters };
  clearSelection();
}

/* ---------- 数据加载 ---------- */
export async function loadRoots() {
  const data = await api.roots();
  state.roots = data.items || [];
}

export async function loadAlbums() {
  const data = await api.albums();
  state.albums = data.items || [];
  return state.albums;
}

export async function loadTags() {
  const data = await api.tags();
  state.tags = data.items || [];
  return state.tags;
}

export async function loadSettings() {
  state.settings = await api.settings();
  return state.settings;
}

export async function bootstrap() {
  try {
    const st = await api.settings();
    state.settings = st;
    state.lang = st.lang === "English" ? "en" : "zh";
  } catch (e) {
    /* ignore */
  }
  await Promise.all([loadRoots(), loadAlbums(), loadTags()]);
  try {
    const stats = await api.stats();
    state.cameras = (stats.by_camera || []).map((c) => c.name);
  } catch (e) {
    state.cameras = [];
  }
  initTabs();
  if (state.settings.start === "时间线") state.view = "timeline";
}



