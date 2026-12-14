<script setup>
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from "vue";
import { loadRoots, loadTags, state, toast, uiAlert, uiConfirm, uiForm, uiPrompt } from "../store";
import { t } from "../i18n";
import { api } from "../api";
import { ALBUM_COLORS, humanSize } from "../utils";
import { useIsActiveTab } from "../composables/tabContext";

const settings = ref({});
const SETTINGS_SECTION_KEY = "iib.settings.section";
const SETTINGS_SCROLL_KEY = "iib.settings.scrollTop";
const isActiveTab = useIsActiveTab();
const activeSection = ref(localStorage.getItem(SETTINGS_SECTION_KEY) || "");
const roots = ref([]);
const cache = ref({ bytes: 0, files: 0, dir: "" });
const backups = ref([]);
const tokens = ref([]);
const recycle = ref({ count: 0, size: 0 });
const watchState = ref({});
const sched = ref(null);
const excludeDraft = ref("");
const treeDirs = ref([]);
const query = ref("");
const loading = ref(true);
const ai = ref({});
const CARD_GROUPS = [
  { key: "albumTimeline", label: "相册 · 时间线" },
  { key: "albumGrid", label: "相册 · 网格" },
  { key: "folderTimeline", label: "文件夹 · 时间线" },
  { key: "folderGrid", label: "文件夹 · 网格" },
  { key: "dupesGrid", label: "重复图 · 网格" },
];

function card(key) {
  return (settings.value.cardStyle || {})[key] || {};
}

function saveCard(key, patch) {
  const all = { ...(settings.value.cardStyle || {}) };
  all[key] = { ...(all[key] || {}), ...patch };
  save({ cardStyle: all });
}

let aiTimer = null;

const aiText = computed(() => {
  const s = ai.value || {};
  if (s.running) {
    return `${s.phase || "运行中"} · ${s.processed || 0}/${s.total || 0} · 已新增 ${s.added || 0}`;
  }
  if (s.error && !s.message) return s.error;
  if (s.message) return s.message;
  return s.model_ready ? "模型已就绪，可运行" : "视觉模型未安装";
});

async function refreshAi() {
  try {
    ai.value = await api.autotagStatus();
  } catch (err) {
    return;
  }
  if (ai.value.running) {
    if (!aiTimer) aiTimer = setInterval(refreshAi, 1200);
  } else if (aiTimer) {
    clearInterval(aiTimer);
    aiTimer = null;
    await loadTags();
    window.dispatchEvent(new CustomEvent("iib:data-changed"));
  }
}

async function runAutoTag(mode) {
  try {
    const r = await api.autotagRun({ mode });
    if (r.ok === false) toast(r.message || "启动失败");
    ai.value = r;
    await refreshAi();
  } catch (err) {
    toast(err.message || "启动失败");
  }
}

async function clearAiTags() {
  if (!(await uiConfirm("清除 AI 标签", "会删除所有 AI 标签及图片关联，不影响手动标签。", { danger: true }))) return;
  const r = await api.autotagClear();
  toast(`已清除 ${r.removed_tags} 个 AI 标签`);
  await loadTags();
  window.dispatchEvent(new CustomEvent("iib:data-changed"));
}
const restorePick = ref("");

const search = computed(() => query.value.trim().toLowerCase());

async function load() {
  loading.value = true;
  const [st, r, c, b, t, rec, db] = await Promise.all([
    api.settings(),
    api.roots(),
    api.cache().catch(() => ({ bytes: 0, files: 0, dir: "" })),
    api.backups().catch(() => ({ items: [] })),
    api.tokens().catch(() => ({ items: [] })),
    api.recycle().catch(() => ({ count: 0, size: 0 })),
    api.dbPath().catch(() => ({ path: "" })),
  ]);
  settings.value = st;
  Object.assign(state.settings, st);
  roots.value = r.items || [];
  cache.value = c;
  backups.value = b.items || [];
  tokens.value = t.items || [];
  recycle.value = rec;
  dbPath.value = db;
  watchState.value = await api.watchStatus().catch(() => ({}));
  sched.value = await api.scheduler().catch(() => null);
  excludeDraft.value = (settings.value.excludes || []).join("\n");
  try {
    const lists = await Promise.all(
      roots.value.map((r) =>
        api
          .folders(r.path)
          .then((d) => (d.items || []).map((i) => ({ name: i.name, path: i.path, root: r.name })))
          .catch(() => [])
      )
    );
    treeDirs.value = lists.flat().slice(0, 80);
  } catch (err) {
    treeDirs.value = [];
  }
  loading.value = false;
  refreshAi();
}

async function save(patch) {
  settings.value = { ...settings.value, ...patch };
  Object.assign(state.settings, patch);
  await api.saveSettings(patch);
  if (patch.watch !== undefined) {
    watchState.value = await api.watchStatus().catch(() => ({}));
  }
  window.dispatchEvent(new CustomEvent("iib:settings-changed", { detail: { source: "settings" } }));
}

async function toggleRoot(r) {
  const next = !r.disabled;
  await api.updateRoot({ path: r.path, disabled: next });
  toast(next ? `已停用「${r.name}」，图片将不再显示` : `已启用「${r.name}」`);
  await loadRoots();
  roots.value = (await api.roots()).items || [];
  window.dispatchEvent(new CustomEvent("iib:data-changed"));
}

async function editRoot(r) {
  const form = await uiForm("编辑根目录", [
    { key: "name", label: "名称", value: r.name },
    {
      key: "kind", label: "类型", type: "select", value: r.kind || "other",
      options: [
        { value: "phone", text: "手机相册" }, { value: "camera", text: "相机" },
        { value: "chat", text: "群聊存图" }, { value: "screenshot", text: "截图" },
        { value: "game", text: "游戏" }, { value: "other", text: "其他" },
      ],
    },
  ]);
  if (!form) return;
  await api.updateRoot({ path: r.path, ...form });
  toast("已保存");
  await load();
}

async function removeRoot(r) {
  if (!(await uiConfirm("移除根目录", `会删除它的索引记录，但磁盘文件不动。\n${r.path}`, { danger: true }))) return;
  await api.removeRoot(r.path, true);
  toast("已移除");
  await load();
}

const scanState = ref({});
const dbPath = ref({});
let scanTimer = null;
const scanText = computed(() => {
  const s = scanState.value || {};
  if (s.error) return `失败：${s.error}`;
  if (s.running) {
    const phase = { count: "统计文件", index: "建立索引", cleanup: "清理失效", meta: "补全元数据" }[s.phase] || s.phase || "扫描中";
    const cur = s.current ? ` · ${String(s.current).split(/[\\/]/).pop()}` : "";
    return `${phase} · ${s.done || 0}/${s.total || 0}${s.added ? ` · 新增 ${s.added}` : ""}${cur}`;
  }
  if (s.finished) return `已完成 · 新增 ${s.added || 0} · 移除 ${s.removed || 0}`;
  return "空闲";
});

async function refreshScan() {
  try {
    scanState.value = await api.scanStatus();
  } catch {
    return;
  }
  if (scanState.value.running) {
    if (!scanTimer) scanTimer = setInterval(refreshScan, 1000);
  } else if (scanTimer) {
    clearInterval(scanTimer);
    scanTimer = null;
    await load();
    window.dispatchEvent(new CustomEvent("iib:data-changed"));
  }
}

async function addRoot() {
  let path = "";
  let pickerFailed = false;
  try {
    const picked = await api.pickFolder();
    path = picked.path || "";
  } catch (err) {
    pickerFailed = true;
    toast(err.message || "无法打开文件夹选择器，改为手动输入");
  }
  if (!path && !pickerFailed) return;
  if (!path) path = await uiPrompt("添加根目录", "", "路径", "D:\\Pictures\\相册");
  if (!path) return;
  try {
    await api.addRoot({ path });
  } catch (err) {
    toast(err.message || "添加失败");
    return;
  }
  toast("已添加，开始扫描");
  await load();
  await startScan(path);
}

async function startScan(root) {
  const r = await api.scan(root);
  if (!r.started) toast(r.message || (r.already ? "扫描已在进行中" : "扫描未启动"));
  else toast("已开始扫描");
  await refreshScan();
}

async function revealDb() {
  if (dbPath.value.path) await api.reveal(dbPath.value.path);
}

async function changeDbPath() {
  let dir = "";
  try {
    dir = (await api.pickFolder()).path || "";
  } catch (err) {
    toast(err.message || "无法打开文件夹选择器");
  }
  if (!dir) dir = await uiPrompt("数据库存放目录", "", "目录", "D:\\IIB数据");
  if (!dir) return;
  if (!(await uiConfirm("更改数据库位置", `将复制当前数据库到：\n${dir}\\iib.db\n\n写入 .env，重启后生效。继续？`))) return;
  const r = await api.setDbPath({ path: dir });
  dbPath.value = r;
  if (r.restart_required) toast("数据库已复制，重启后使用新位置");
  else toast("已更新");
}

async function pauseScan() {
  await api.scanPause();
  await refreshScan();
}

async function resumeScan() {
  await api.scanResume();
  await refreshScan();
}

async function rebuild() {
  if (!(await uiConfirm("重建索引", "清空元数据并重新扫描全部根目录，可能耗时较长。", { danger: true }))) return;
  const r = await api.rebuildIndex();
  toast(`重建完成，补全 ${r.meta_synced} 张`);
}

async function rescanMeta() {
  const r = await api.syncMeta({ limit: 100000, force: true });
  toast(`已重扫 ${r.synced} 张`);
}

const excludeLines = computed(() =>
  excludeDraft.value
    .split(/\r?\n/)
    .map((s) => s.trim())
    .filter(Boolean)
);

function dirChecked(name) {
  return excludeLines.value.includes(name);
}

function toggleDir(name) {
  const lines = new Set(excludeLines.value);
  if (lines.has(name)) lines.delete(name);
  else lines.add(name);
  excludeDraft.value = [...lines].join("\n");
}

async function saveExcludes(text) {
  const list = text.split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
  await save({ excludes: list });
  toast(`已保存 ${list.length} 条排除规则`);
}

async function clearCache() {
  await api.clearCache();
  toast("缓存已清理");
  await load();
}

async function backupNow() {
  const r = await api.backupNow();
  toast(r.ok ? "备份完成" : `备份失败：${r.error || "未知原因"}`);
  await load();
}

async function restoreBackup(name) {
  if (!(await uiConfirm("恢复备份", `用「${name}」覆盖当前数据库？恢复后需要重启服务。`, { danger: true }))) return;
  await api.restoreBackup(name);
  toast("恢复完成，请重启服务");
}

async function newToken() {
  const name = await uiPrompt("生成访问令牌", "我的手机", "设备名称");
  if (!name) return;
  const r = await api.createToken(name);
  await uiAlert("令牌（只显示一次，请复制保存）", r.token || r.name || "已生成");
  await load();
}

async function delToken(t) {
  if (!(await uiConfirm("撤销令牌", "该设备将立即失去访问权限", { danger: true }))) return;
  await api.deleteToken(t.id);
  await load();
}

async function clearRecycle() {
  if (!(await uiConfirm("清空回收站", "彻底删除回收站里的所有文件？", { danger: true }))) return;
  const data = await api.recycle();
  const ids = (data.items || []).map((x) => x.id);
  if (ids.length) await api.purge(ids);
  toast("已清空");
  await load();
}

async function rebuildRecycle() {
  const r = await api.rebuildRecycle();
  toast(`补回 ${r.added} 条记录`);
  await load();
}

const navSections = computed(() => [
  "图库与扫描",
  ...sections.value.map((s) => s.title),
  "卡片样式",
  "排除规则",
  "元数据操作",
  "AI 功能",
  "缓存",
  "备份",
  "远程访问",
  "危险区",
  "关于",
]);

function gotoSection(title, smooth = true) {
  activeSection.value = title;
  localStorage.setItem(SETTINGS_SECTION_KEY, title);
  const el = document.getElementById("sec-" + title);
  if (el) el.scrollIntoView({ behavior: smooth ? "smooth" : "auto", block: "start" });
}

const sections = computed(() => {
  const q = search.value;
  const list = [
    {
      title: "常规",
      rows: [
        { label: "界面语言", desc: "切换后立即生效", type: "select", key: "lang", options: ["中文", "English"] },
        { label: "主题", desc: "跟随系统或手动指定深浅", type: "select", key: "theme", options: ["跟随系统", "浅色", "深色"] },
        { label: "启动页", desc: "打开应用先看到什么", type: "select", key: "start", options: ["相册画廊", "时间线"] },
      ],
    },
    {
      title: "显示",
      rows: [
        { label: "缩略图档位", desc: "256 / 512 / 1024，越大越清晰", type: "select", key: "thumb", options: ["256", "512", "1024"] },
        { label: "网格密度", desc: "卡片最小宽度（140–300px）", type: "range", key: "density", min: 140, max: 300 },
        { label: "时间线粒度", desc: "按天或按月分组", type: "select", key: "bucket", options: ["天", "月"] },
        { label: "相册内折叠重复", desc: "同一像素只显示一张，角标可展开", type: "switch", key: "collapse" },
        { label: "隐藏下载相册和导出文件夹", desc: "相册页不显示这两个按钮", type: "switch", key: "hideAlbumExport" },
      ],
    },
    {
      title: "预览与沉浸流",
      rows: [
        { label: "沉浸流填充", desc: "完整显示或铺满裁切", type: "select", key: "fill", options: ["完整显示", "铺满裁切"] },
      ],
    },
    {
      title: "详情页",
      rows: [
        { label: "缩放下限", desc: "详情页滚轮最小比例（%）", type: "number", key: "zoomMin", min: 25, max: 1000, step: 10 },
        { label: "缩放上限", desc: "详情页滚轮最大比例（%）", type: "number", key: "zoomMax", min: 50, max: 2000, step: 10 },
        { label: "点击图片切换下一张", desc: "关闭后点击图片不翻页，避免缩放时误触", type: "switch", key: "clickToNext" },
      ],
    },
    {
      title: "重复与相似",
      rows: [
        { label: "相似图阈值", desc: "pHash 汉明距离，越小越严格（默认 8）", type: "range", key: "similarThreshold", min: 0, max: 20 },
      ],
    },
    {
      title: "元数据",
      rows: [
        { label: "提取 GPS", desc: "默认关闭；关闭时会清空已存坐标", type: "switch", key: "gps" },
        { label: "颜色指纹", desc: "支持按色系筛选", type: "switch", key: "color" },
      ],
    },
  ];
  return list
    .map((s) => ({ ...s, rows: s.rows.filter((r) => !q || `${r.label}${r.desc}`.toLowerCase().includes(q)) }))
    .filter((s) => s.rows.length || !q);
});

function applySearchFilter() {
  const q = search.value;
  document.querySelectorAll(".set-main .sect").forEach((sec) => {
    const title = (sec.querySelector("h3")?.textContent || "").toLowerCase();
    const titleMatch = !!q && title.includes(q);
    let any = false;
    sec.querySelectorAll(".srow").forEach((row) => {
      const match =
        !q || titleMatch || (row.textContent || "").toLowerCase().includes(q);
      row.style.display = match ? "" : "none";
      if (match) any = true;
    });
    sec.style.display = !q || any ? "" : "none";
  });
  document.querySelectorAll(".set-nav button").forEach((btn) => {
    const sec = document.getElementById("sec-" + btn.textContent);
    btn.style.display = !q || (sec && sec.style.display !== "none") ? "" : "none";
  });
}

watch(
  [search, loading, roots, tokens, backups],
  async () => {
    await nextTick();
    applySearchFilter();
  },
  { deep: true }
);

async function onExternalSettings(e) {
  if (e.detail?.source === "settings") return;
  try {
    const st = await api.settings();
    settings.value = { ...settings.value, ...st };
    Object.assign(state.settings, st);
  } catch (err) {
    /* 忽略 */
  }
}

let settingsScroller = null;
let restoringSettings = false;

function onSettingsScroll() {
  if (!isActiveTab() || restoringSettings || !settingsScroller) return;
  localStorage.setItem(SETTINGS_SCROLL_KEY, String(settingsScroller.scrollTop));
}

onMounted(async () => {
  window.addEventListener("iib:settings-changed", onExternalSettings);
  await load();
  await nextTick();
  settingsScroller = document.querySelector(".content");
  if (!settingsScroller) return;
  settingsScroller.addEventListener("scroll", onSettingsScroll, { passive: true });

  const savedTop = Number(localStorage.getItem(SETTINGS_SCROLL_KEY) || 0);
  const last = localStorage.getItem(SETTINGS_SECTION_KEY);
  restoringSettings = true;
  if (savedTop > 0) {
    settingsScroller.scrollTop = savedTop;
  } else if (last && document.getElementById("sec-" + last)) {
    gotoSection(last, false);
  }
  setTimeout(() => {
    restoringSettings = false;
  }, 60);
});
onUnmounted(() => {
  window.removeEventListener("iib:settings-changed", onExternalSettings);
  if (aiTimer) clearInterval(aiTimer);
  if (scanTimer) clearInterval(scanTimer);
  if (settingsScroller) settingsScroller.removeEventListener("scroll", onSettingsScroll);
});
</script>

<template>
  <div>
    <div class="view-head">
      <h1>{{ t('title.settings', state.lang) }}</h1>
      <span class="meta">修改即时保存</span>
    </div>

    <div class="set-search">
      <input v-model="query" placeholder="搜索设置项，如 缓存 / GPS / 监听 / 备份" />
    </div>

    <div class="set-layout">
      <nav class="set-nav">
        <button v-for="item in navSections" :key="item" :class="{ on: activeSection === item }" @click="gotoSection(item)">{{ item }}</button>
      </nav>
      <div class="set-main">
        <div v-if="loading" class="empty">加载中…</div>
        <template v-else>
      <div class="sect" id="sec-图库与扫描">
        <h3>图库与扫描</h3>
        <div class="srow">
          <div class="lab"><b>扫描进度</b><span>{{ scanText }}</span></div>
          <div class="ctl">
            <button v-if="scanState.running && !scanState.paused" class="btn" @click="pauseScan">暂停</button>
            <button v-if="scanState.running && scanState.paused" class="btn" @click="resumeScan">继续</button>
          </div>
        </div>
        <div v-for="r in roots" :key="r.path" class="srow">
          <div class="lab"><b>{{ r.name }}</b><span>{{ r.path }} · {{ r.count }} 张<template v-if="r.disabled"> · 已停用</template></span></div>
          <div class="ctl">
            <button class="btn" @click="editRoot(r)">编辑</button>
            <button class="btn" @click="toggleRoot(r)">{{ r.disabled ? "启用" : "停用" }}</button>
            <button class="btn danger" @click="removeRoot(r)">移除</button>
          </div>
        </div>
        <div class="srow">
          <div class="lab"><b>添加根目录</b><span>登记文件夹，不移动文件</span></div>
          <div class="ctl"><button class="btn" @click="addRoot">＋ 添加</button></div>
        </div>
        <div class="srow">
          <div class="lab"><b>数据库位置</b><span>{{ dbPath.path || "读取中…" }}<template v-if="dbPath.size"> · {{ humanSize(dbPath.size) }}</template> · 更改后需重启</span></div>
          <div class="ctl">
            <button class="btn" @click="changeDbPath">更改</button>
            <button class="btn" @click="revealDb">打开文件夹</button>
          </div>
        </div>
        <div class="srow">
          <div class="lab"><b>立即扫描</b><span>扫描所有启用的根目录</span></div>
          <div class="ctl"><button class="btn" @click="startScan">开始扫描</button></div>
        </div>
        <div class="srow">
          <div class="lab"><b>自动扫描</b><span>后台按间隔增量扫描</span></div>
          <div class="ctl">
            <div class="switch" :class="{ on: settings.autoScan !== false }" @click="save({ autoScan: !(settings.autoScan !== false) })"><i></i></div>
          </div>
        </div>
        <div class="srow">
          <div class="lab"><b>扫描间隔</b><span>默认 90 秒</span></div>
          <div class="ctl">
            <select class="sselect" :value="settings.scanInterval" @change="save({ scanInterval: $event.target.value })">
              <option v-for="o in ['60 秒', '90 秒', '5 分钟', '30 分钟']" :key="o" :value="o">{{ o }}</option>
            </select>
          </div>
        </div>
        <div class="srow">
          <div class="lab"><b>响应文件系统更改</b><span>监控根目录，自动更新索引并刷新界面</span></div>
          <div class="ctl">
            <div class="switch" :class="{ on: settings.watch }" @click="save({ watch: !settings.watch })"><i></i></div>
          </div>
        </div>
        <div class="srow">
          <div class="lab"><b>监听状态</b>
            <span>{{ settings.watch
              ? `监听中 · 已跟踪 ${watchState.watched || 0} 个文件 · 最近变更 ${watchState.last_change || '暂无'}`
              : '已关闭（仅定时/手动扫描）' }}</span>
          </div>
          <div class="ctl"></div>
        </div>
        <div class="srow">
          <div class="lab"><b>调度状态</b>
            <span v-if="sched">{{ sched.enabled
              ? `已开启 · 每 ${sched.interval_seconds >= 120 ? Math.round(sched.interval_seconds / 60) + ' 分钟' : (sched.interval_seconds || 90) + ' 秒'} · 上次 ${sched.last_run || '尚未运行'} · 已运行 ${sched.runs} 次`
              : "已关闭（只手动扫描）" }}</span>
            <span v-else>读取中…</span>
          </div>
          <div class="ctl"></div>
        </div>
        <div class="srow">
          <div class="lab"><b>重建索引</b><span>清空元数据并重新扫描</span></div>
          <div class="ctl"><button class="btn danger" @click="rebuild">重建</button></div>
        </div>
      </div>

      <div v-for="s in sections" :key="s.title" :id="'sec-' + s.title" class="sect">
        <h3>{{ s.title }}</h3>
        <div v-for="row in s.rows" :key="row.key" class="srow">
          <div class="lab"><b>{{ row.label }}</b><span>{{ row.desc }}</span></div>
          <div class="ctl">
            <select v-if="row.type === 'select'" class="sselect" :value="settings[row.key]" @change="save({ [row.key]: $event.target.value })">
              <option v-for="o in row.options" :key="o" :value="o">{{ o }}</option>
            </select>
            <input
              v-else-if="row.type === 'range'"
              type="range" :min="row.min" :max="row.max" :value="settings[row.key]"
              style="width: 150px; accent-color: #d03f0a"
              @input="settings[row.key] = +$event.target.value"
              @change="save({ [row.key]: +$event.target.value })"
            />
            <input
              v-else-if="row.type === 'number'"
              class="num-input"
              type="number"
              :min="row.min" :max="row.max" :step="row.step || 1"
              :value="Number(settings[row.key]) || 0"
              @input="settings[row.key] = +$event.target.value"
              @change="save({ [row.key]: Math.max(row.min, Math.min(row.max, +$event.target.value || 0)) })"
            />
            <div
              v-else-if="row.type === 'switch'"
              class="switch" :class="{ on: settings[row.key] }"
              @click="save({ [row.key]: !settings[row.key] })"
            ><i></i></div>
          </div>
        </div>
      </div>

      <div class="sect" id="sec-卡片样式">
        <h3>卡片样式</h3>
        <div v-for="g in CARD_GROUPS" :key="g.key" class="srow">
          <div class="lab"><b>{{ g.label }}</b><span>信息 / 填充 / 边框颜色 / 背景</span></div>
          <div class="ctl cs-controls">
            <label class="cs-switch">
              <input
                type="checkbox"
                :checked="!!card(g.key).info"
                @change="saveCard(g.key, { info: $event.target.checked })"
              />
              信息
            </label>
            <select class="sselect" :value="card(g.key).fill || 'contain'" @change="saveCard(g.key, { fill: $event.target.value })">
              <option value="contain">完整显示</option>
              <option value="cover">铺满裁切</option>
            </select>
            <input
              class="cs-color"
              type="color"
              :value="card(g.key).border || '#31353b'"
              title="边框颜色"
              @change="saveCard(g.key, { border: $event.target.value })"
            />
            <select class="sselect" :value="card(g.key).bg || 'theme'" @change="saveCard(g.key, { bg: $event.target.value })">
              <option value="theme">背景：跟随主题</option>
              <option value="black">背景：纯黑</option>
              <option value="white">背景：纯白</option>
              <option value="card">背景：面板色</option>
            </select>
          </div>
        </div>
      </div>

      <div class="sect" id="sec-排除规则">
        <h3>排除规则</h3>
        <div class="desc" style="color: var(--dim); font-size: 12px; padding: 0 0 8px">
          目录名或通配符，每行一个；扫描时整棵子树都会跳过。系统目录（.git / node_modules / $RECYCLE.BIN 等）已内置。
        </div>
        <div class="srow" style="align-items: flex-start">
          <div class="lab">
            <b>自定义排除</b>
            <span>例如 cache、*.tmp、广告</span>
            <textarea
              v-model="excludeDraft"
              class="ex-box"
            ></textarea>
          </div>
          <div class="ctl"><button class="btn" @click="saveExcludes(excludeDraft)">保存并生效</button></div>
        </div>
        <div v-if="treeDirs.length" class="exclude-tree">
          <div class="ex-title">目录树勾选（勾上就把目录名加入排除，扫描时整棵子树跳过）</div>
          <div class="ex-list">
            <label v-for="d in treeDirs" :key="d.path" class="ex-dir">
              <input type="checkbox" :checked="dirChecked(d.name)" @change="toggleDir(d.name)" />
              <span>{{ d.name }}</span>
              <em>{{ d.root }}</em>
            </label>
          </div>
        </div>
      </div>

      <div class="sect" id="sec-元数据操作">
        <h3>元数据操作</h3>
        <div class="srow">
          <div class="lab"><b>重扫 EXIF</b><span>元数据规则更新后强制重解析</span></div>
          <div class="ctl"><button class="btn" @click="rescanMeta">重扫</button></div>
        </div>
      </div>

      <div class="sect" id="sec-AI 功能">
    <h3>AI 功能 · 自动标签</h3>
    <div class="srow">
      <div class="lab"><b>规则标签</b><span>按文件名、目录、EXIF、尺寸、格式、主色生成；不联网，秒级完成</span></div>
      <div class="ctl"><button class="btn" :disabled="ai.running" @click="runAutoTag('rules')">运行规则标签</button></div>
    </div>
    <div class="srow">
      <div class="lab"><b>视觉标签（CLIP）</b><span>本地模型识别风景 / 人物 / 猫狗 / 截图 / 动漫等，约 0.1 秒/张</span></div>
      <div class="ctl"><button class="btn primary" :disabled="ai.running || !ai.model_ready" @click="runAutoTag('visual')">运行视觉标签</button></div>
    </div>
    <div class="srow">
      <div class="lab"><b>规则 + 视觉</b><span>一次跑完两层，重复执行不会重复挂标签</span></div>
      <div class="ctl"><button class="btn" :disabled="ai.running || !ai.model_ready" @click="runAutoTag('all')">全部执行</button></div>
    </div>
    <div class="srow">
      <div class="lab"><b>WD14 反推（二次元）</b><span>Danbooru 词表，适合动漫/插画；只处理路径包含下方关键词的图片</span></div>
      <div class="ctl">
        <button class="btn" :disabled="ai.running || !ai.wd14_ready" @click="runAutoTag('wd14')">运行 WD14</button>
      </div>
    </div>
    <div class="srow">
      <div class="lab"><b>WD14 范围</b><span>路径关键词，逗号分隔；默认只跑「二次元」目录</span></div>
      <div class="ctl">
        <input class="wd14-input" :value="settings.wd14Paths" placeholder="二次元" @change="save({ wd14Paths: $event.target.value })" />
      </div>
    </div>
    <div class="srow">
      <div class="lab"><b>WD14 阈值 / 上限</b><span>阈值越高标签越少；每张最多保留几个</span></div>
      <div class="ctl">
        <select class="sselect" :value="settings.wd14Threshold" @change="save({ wd14Threshold: $event.target.value })">
          <option value="0.35">宽松 0.35</option>
          <option value="0.45">默认 0.45</option>
          <option value="0.55">严格 0.55</option>
        </select>
        <select class="sselect" :value="String(settings.wd14MaxTags || 8)" @change="save({ wd14MaxTags: Number($event.target.value) })">
          <option value="4">最多 4 个</option>
          <option value="8">最多 8 个</option>
          <option value="12">最多 12 个</option>
        </select>
      </div>
    </div>
    <div class="srow">
      <div class="lab"><b>任务状态</b><span>{{ aiText }}</span></div>
      <div class="ctl">
        <button class="btn" @click="refreshAi">刷新</button>
        <button class="btn danger" @click="clearAiTags">清除 AI 标签</button>
      </div>
    </div>
  </div>

  <div class="sect" id="sec-缓存">
        <h3>缓存</h3>
        <div class="srow">
          <div class="lab"><b>缩略图缓存</b><span>{{ cache.files }} 个文件 · {{ humanSize(cache.bytes) }} · {{ cache.dir }}</span></div>
          <div class="ctl"><button class="btn" @click="clearCache">清理缓存</button></div>
        </div>
        <div class="srow">
          <div class="lab"><b>上限</b><span>超过后按最久未用淘汰</span></div>
          <div class="ctl">
            <select class="sselect" :value="settings.cacheMax" @change="save({ cacheMax: $event.target.value })">
              <option v-for="o in ['2 GB', '4 GB', '8 GB', '16 GB']" :key="o" :value="o">{{ o }}</option>
            </select>
          </div>
        </div>
      </div>

      <div class="sect" id="sec-备份">
        <h3>备份</h3>
        <div class="srow">
          <div class="lab"><b>自动备份</b><span>每天首次启动自动备份 iib.db（由后端维护任务执行，保留 7 份）</span></div>
          <div class="ctl"></div>
        </div>
        <div class="srow">
          <div class="lab"><b>立即备份 / 最近备份</b>
            <span>{{ backups.slice(0, 3).map((b) => b.name).join(' · ') || '还没有备份' }}</span>
          </div>
          <div class="ctl"><button class="btn" @click="backupNow">立即备份</button></div>
        </div>
        <div class="srow">
          <div class="lab"><b>从备份恢复</b><span>会先备份当前库，恢复后需重启服务</span></div>
          <div class="ctl">
            <select class="sselect" v-model="restorePick">
              <option v-for="b in backups" :key="b.name" :value="b.name">{{ b.name }}</option>
            </select>
            <button class="btn danger" @click="restorePick && restoreBackup(restorePick)">恢复</button>
          </div>
        </div>
      </div>

      <div class="sect" id="sec-远程访问">
        <h3>远程访问</h3>
        <div class="srow">
          <div class="lab"><b>监听地址</b><span>0.0.0.0 允许局域网访问（需重启服务）</span></div>
          <div class="ctl">
            <select class="sselect" :value="settings.listen" @change="save({ listen: $event.target.value })">
              <option value="127.0.0.1">127.0.0.1</option>
              <option value="0.0.0.0">0.0.0.0</option>
            </select>
          </div>
        </div>
        <div class="srow">
          <div class="lab"><b>启用令牌校验</b><span>开启后局域网访问 /api/v1 需携带令牌</span></div>
          <div class="ctl">
            <div class="switch" :class="{ on: settings.remote }" @click="save({ remote: !settings.remote })"><i></i></div>
          </div>
        </div>
        <div class="srow">
          <div class="lab"><b>设备令牌</b><span>每个设备一个，可单独撤销</span></div>
          <div class="ctl"><button class="btn" @click="newToken">生成令牌</button></div>
        </div>
        <div v-for="t in tokens" :key="t.id" class="srow">
          <div class="lab"><b>{{ t.name }}</b>
            <span>创建于 {{ (t.created_at || '').slice(0, 10) }}<template v-if="t.last_used_at"> · 最近使用 {{ t.last_used_at.slice(0, 16).replace('T', ' ') }}</template><template v-else> · 未使用</template></span>
          </div>
          <div class="ctl"><button class="btn danger" @click="delToken(t)">撤销</button></div>
        </div>
      </div>

      <div class="sect danger-zone" id="sec-危险区">
        <h3>危险区</h3>
        <div class="srow">
          <div class="lab"><b>回收站</b><span>{{ recycle.count }} 个文件 · {{ humanSize(recycle.size) }}</span></div>
          <div class="ctl">
            <button class="btn" @click="rebuildRecycle">重建记录</button>
            <button class="btn danger" @click="clearRecycle">清空</button>
          </div>
        </div>
      </div>

      <div class="sect" id="sec-关于">
        <h3>关于</h3>
        <div class="srow">
          <div class="lab"><b>版本</b><span>0.1.0 · 基于 IIB 改造（Vue 版）</span></div>
          <div class="ctl"></div>
        </div>
      </div>
        </template>
      </div>
    </div>
  </div>
</template>


