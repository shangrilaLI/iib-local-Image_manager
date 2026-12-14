<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import { clearSelection, navigate, state, toast } from "../store";
import { t } from "../i18n";
import { api } from "../api";

const q = ref(state.q || "");
const suggestOpen = ref(false);
const history = ref(JSON.parse(localStorage.getItem("iib.search.history") || "[]"));
const scanBanner = ref(false);
const scan = ref({ phase: "idle", done: 0, total: 0, added: 0, removed: 0, paused: false });
const scanStart = ref(0);
const scanEta = ref("");

const styleOpen = ref(false);
const styleWrap = ref(null);
const isDupesView = computed(() => state.view === "dupes");
const styleKey = computed(() => {
  const ctx = isDupesView.value ? "dupes" : state.view === "folders" ? "folder" : "album";
  const layout = isDupesView.value ? "grid" : state.layout;
  return ctx + (layout === "grid" ? "Grid" : "Timeline");
});
const styleCfg = computed(() => (state.settings.cardStyle || {})[styleKey.value] || {});
const styleEnabled = computed(() =>
  isDupesView.value ? true : state.layout !== "masonry"
);
const styleLabel = computed(() => {
  if (isDupesView.value) return "重复图 · 网格";
  const ctx = state.view === "folders" ? "文件夹" : "相册";
  return `${ctx} · ${state.layout === "grid" ? "网格" : "时间线"}`;
});

async function saveCard(patch) {
  const all = { ...(state.settings.cardStyle || {}) };
  all[styleKey.value] = { ...(all[styleKey.value] || {}), ...patch };
  state.settings.cardStyle = all;
  await api.saveSettings({ cardStyle: all });
  window.dispatchEvent(new CustomEvent("iib:settings-changed", { detail: { source: "view" } }));
}

function setDensity(e) {
  state.settings.density = +e.target.value;
}
function commitDensity(e) {
  api.saveSettings({ density: +e.target.value }).then(() => {
    window.dispatchEvent(new CustomEvent("iib:settings-changed", { detail: { source: "view" } }));
  });
}

function onDocClick(e) {
  if (styleOpen.value && styleWrap.value && !styleWrap.value.contains(e.target)) {
    styleOpen.value = false;
  }
}
onMounted(() => document.addEventListener("click", onDocClick));
onUnmounted(() => document.removeEventListener("click", onDocClick));

function updateEta() {
  const s = scan.value;
  if (!s.total || !s.done || s.done >= s.total || !scanStart.value) {
    scanEta.value = "";
    return;
  }
  const elapsed = (Date.now() - scanStart.value) / 1000;
  const perItem = elapsed / s.done;
  const remain = Math.max(0, Math.round(perItem * (s.total - s.done)));
  scanEta.value = remain > 60 ? `剩余约 ${Math.ceil(remain / 60)} 分钟` : `剩余约 ${remain} 秒`;
}

const suggestions = computed(() => {
  const needle = q.value.trim().toLowerCase();
  const rows = [];
  history.value.slice(0, 5).forEach((h) => rows.push({ kind: "历史", label: h, value: h }));
  state.albums.forEach((a) => {
    if (rows.length < 9 && a.name.toLowerCase().includes(needle)) {
      rows.push({ kind: "相册", label: a.name, value: a.name });
    }
  });
  state.tags.forEach((t) => {
    if (rows.length < 11 && t.name.toLowerCase().includes(needle)) {
      rows.push({ kind: "标签", label: t.name, value: t.name });
    }
  });
  return rows;
});

function blurSuggest() {
  setTimeout(() => (suggestOpen.value = false), 160);
}

function remember(value) {
  if (!value) return;
  history.value = [value, ...history.value.filter((x) => x !== value)].slice(0, 10);
  localStorage.setItem("iib.search.history", JSON.stringify(history.value));
}

function submit(value) {
  const text = (value ?? q.value).trim();
  q.value = text;
  remember(text);
  suggestOpen.value = false;

  const photoViews = ["timeline", "album", "folders", "gallery"];
  const inPlaceViews = [...photoViews, "tags", "dupes", "recycle"];
  if (!text) {
    state.q = "";
    state.searchScope = "";
    if (!inPlaceViews.includes(state.view)) navigate({ view: "timeline", q: "", searchScope: "" });
    return;
  }

  let scope = "全部图片";
  if (state.view === "gallery") {
    scope = "全部相册";
  } else if (state.view === "album" && state.albumId) {
    scope = `相册「${state.albumName || ""}」及子相册`;
  } else if (state.view === "folders" && state.folderPath) {
    scope = `文件夹「${state.folderPath.split(/[\\/]/).filter(Boolean).pop() || state.folderPath}」及子目录`;
  }

  if (!inPlaceViews.includes(state.view)) {
    navigate({ view: "timeline", q: text, searchScope: scope });
    return;
  }
  if (state.view === "tags") scope = "标签";
  else if (state.view === "dupes") scope = "重复图";
  else if (state.view === "recycle") scope = "回收站";

  // 留在当前视图：由 AlbumView / FoldersView / GalleryView / TimelineView 各自监听 state.q
  state.searchScope = scope;
  state.q = text;
}

function setLayout(layout) {
  state.layout = layout;
  if (state.view === "gallery") navigate({ view: "timeline" });
}

function setMode(mode) {
  state.mode = mode;
  if (mode === "manage" && state.view !== "folders") {
    navigate({ view: "folders", folderPath: "" });
  } else if (mode === "album" && state.view === "folders") {
    navigate({ view: "gallery", albumId: null, albumName: "" });
  }
}

async function startScan() {
  const r = await api.scan();
  if (r.message) return toast(r.message);
  scanBanner.value = true;
  scanStart.value = Date.now();
  pollScan();
}

async function pollScan() {
  const s = await api.scanStatus();
  scan.value = s;
  updateEta();
  if (s.running || s.phase !== "idle") scanBanner.value = true;
  if (!s.running) {
    setTimeout(() => (scanBanner.value = false), 2500);
    return;
  }
  setTimeout(pollScan, 800);
}

async function togglePause() {
  if (scan.value.paused) await api.scanResume();
  else await api.scanPause();
  pollScan();
}

function selectAll() {
  state.selection = new Set(state.photos.map((p) => p.id));
  if (state.photos.length) toast(`已全选 ${state.photos.length} 张`);
}

const allSelected = computed(
  () => state.photos.length > 0 && state.photos.every((p) => state.selection.has(p.id))
);

function toggleSelectAll() {
  if (allSelected.value) {
    clearSelection();
    return;
  }
  selectAll();
}

function openImmersive() {
  if (!state.photos.length) return toast("当前没有图片");
  state.immersive = { open: true, items: state.photos, index: 0 };
}

watch(
  () => state.view,
  (view) => {
    if (view === "folders") state.mode = "manage";
    else state.mode = "album";
  }
);

watch(
  () => state.q,
  (v) => (q.value = v || "")
);
</script>

<template>
  <div>
    <div class="top">
      <div class="search" @focusin="suggestOpen = true">
        🔍
        <input
          v-model="q"
          :placeholder="t('top.search', state.lang)"
          @keydown.enter="submit()"
          @focus="suggestOpen = true"
          @blur="blurSuggest"
        />
        <div class="suggest" :class="{ on: suggestOpen && suggestions.length }">
          <div v-for="(s, i) in suggestions" :key="i" class="sg" @mousedown.prevent="submit(s.value)">
            {{ s.label }}<span class="k">{{ s.kind }}</span>
          </div>
        </div>
      </div>

      <div v-if="['timeline', 'album', 'folders'].includes(state.view)" class="seg" id="layoutSeg">
        <button :class="{ on: state.layout === 'timeline' }" @click="setLayout('timeline')">{{ t("top.layout.timeline", state.lang) }}</button>
        <button :class="{ on: state.layout === 'grid' }" @click="setLayout('grid')">{{ t("top.layout.grid", state.lang) }}</button>
        <button :class="{ on: state.layout === 'masonry' }" @click="setLayout('masonry')">{{ t("top.layout.masonry", state.lang) }}</button>
      </div>
      <div v-if="['timeline', 'album', 'folders', 'dupes'].includes(state.view)" class="style-wrap" ref="styleWrap">
        <button class="btn" :class="{ on: styleOpen }" @click.stop="styleOpen = !styleOpen">⚙ 视图设置</button>
        <div v-if="styleOpen" class="style-pop" @click.stop>
          <div class="sp-title">
            <b>{{ styleLabel }}</b>
            <button class="sp-link" @click="navigate({ view: 'settings' }); styleOpen = false">完整设置</button>
          </div>
          <template v-if="styleEnabled">
            <div class="sp-row">
              <span>显示信息</span>
              <div class="switch" :class="{ on: !!styleCfg.info }" @click="saveCard({ info: !styleCfg.info })"><i></i></div>
            </div>
            <div class="sp-row">
              <span>填充</span>
              <select class="sselect" :value="styleCfg.fill || 'contain'" @change="saveCard({ fill: $event.target.value })">
                <option value="contain">完整显示</option>
                <option value="cover">铺满裁切</option>
              </select>
            </div>
            <div class="sp-row">
              <span>边框颜色</span>
              <input class="sp-color" type="color" :value="styleCfg.border || '#31353b'" @change="saveCard({ border: $event.target.value })" />
            </div>
            <div class="sp-row">
              <span>背景</span>
              <select class="sselect" :value="styleCfg.bg || 'theme'" @change="saveCard({ bg: $event.target.value })">
                <option value="theme">跟随主题</option>
                <option value="black">纯黑</option>
                <option value="white">纯白</option>
                <option value="card">面板色</option>
              </select>
            </div>
          </template>
          <div v-else class="sp-note">瀑布流按原图比例，不使用卡片样式</div>
          <div class="sp-row">
            <span>网格密度</span>
            <input type="range" min="140" max="300" :value="Number(state.settings.density) || 190"
              style="width: 130px; accent-color: #d03f0a" @input="setDensity" @change="commitDensity" />
          </div>
        </div>
      </div>
      <button v-if="state.photos.length && ['timeline', 'album', 'folders'].includes(state.view)" class="btn" :title="allSelected ? '取消全选' : '全选当前列表（Ctrl+A）'" @click="toggleSelectAll">{{ allSelected ? "全不选" : "全选" }}</button>
        <button v-if="state.photos.length && ['timeline', 'album', 'folders'].includes(state.view)" class="btn primary" @click="openImmersive">▶ {{ t("top.immersive", state.lang) }} <span style="opacity: 0.7">F</span></button>
      <button class="btn" @click="startScan">{{ t("top.scan", state.lang) }}</button>
    </div>

    <div class="scan" v-if="scanBanner">
      <span>
        {{ scan.phase === 'count' ? '正在统计文件…' : scan.phase === 'index'
          ? `正在索引 ${scan.done} / ${scan.total}` : scan.phase === 'cleanup' ? '清理失效记录…'
          : scan.phase === 'meta' ? '解析元数据…' : '扫描完成' }}
      </span>
      <span class="bar"><i :style="{ width: (scan.total ? Math.round((scan.done / scan.total) * 100) : 4) + '%' }"></i></span>
      <span>{{ scan.paused ? '已暂停' : `新增 ${scan.added} · 移除 ${scan.removed}` }}</span>
      <span v-if="scanEta">{{ scanEta }}</span>
      <button class="btn" style="padding: 3px 9px; font-size: 12px" @click="togglePause">
        {{ scan.paused ? '继续' : '暂停' }}
      </button>
      <button class="btn" style="padding: 3px 9px; font-size: 12px" @click="scanBanner = false">隐藏</button>
    </div>
  </div>
</template>

