<script setup>
import { computed, onMounted, watch } from "vue";
import Sidebar from "./components/Sidebar.vue";
import TopBar from "./components/TopBar.vue";
import ViewTabs from "./components/ViewTabs.vue";
import BatchBar from "./components/BatchBar.vue";
import Immersive from "./components/Immersive.vue";
import TiktokViewer from "./components/TiktokViewer.vue";
import Wd14Dialog from "./components/Wd14Dialog.vue";
import DialogHost from "./components/DialogHost.vue";
import ContextMenu from "./components/ContextMenu.vue";
import ToastHost from "./components/ToastHost.vue";
import GalleryView from "./views/GalleryView.vue";
import TimelineView from "./views/TimelineView.vue";
import AlbumView from "./views/AlbumView.vue";
import FoldersView from "./views/FoldersView.vue";
import TagsView from "./views/TagsView.vue";
import DupesView from "./views/DupesView.vue";
import RecycleView from "./views/RecycleView.vue";
import StatsView from "./views/StatsView.vue";
import SettingsView from "./views/SettingsView.vue";
import RuleEditor from "./components/RuleEditor.vue";
import { bootstrap, closeCtx, currentTabState, loadAlbums, loadTags, navigate, openCtx, state, syncActiveTab, toast } from "./store";
import { api } from "./api";

const views = {
  gallery: GalleryView,
  timeline: TimelineView,
  album: AlbumView,
  folders: FoldersView,
  tags: TagsView,
  dupes: DupesView,
  recycle: RecycleView,
  stats: StatsView,
  settings: SettingsView,
};

const currentView = computed(() => views[state.view] || GalleryView);
const viewKey = computed(
  () => `${state.view}|${state.albumId || ""}|${state.folderPath || ""}|${state.q || ""}|${state.refreshTick}`
);

let changesTimer = null;

async function pollChanges() {
  try {
    const r = await api.changes(state.revision || 0);
    if (r.changed) {
      state.revision = r.revision;
      if (r.enabled && ["timeline", "gallery", "album", "folders"].includes(state.view)) {
        window.dispatchEvent(new CustomEvent("iib:data-changed"));
        toast("检测到文件变化，已刷新");
      }
    }
  } catch (e) {
    /* ignore */
  }
  clearTimeout(changesTimer);
  changesTimer = setTimeout(pollChanges, 5000);
}

async function onPageCtx(e) {
  if (e.target.closest(".card, .album-card, .row, .srow, .item, .viewtabs, .ctxmenu")) return;
  e.preventDefault();
  const items = [
    {
      label: "打开第一个根目录",
      run: () => {
        const first = state.roots[0];
        if (!first) return toast("还没有根目录");
        api.reveal(first.path, false);
      },
    },
    {
      label: "打开缓存目录",
      run: async () => {
        const info = await api.cache().catch(() => null);
        if (info && info.dir) api.reveal(info.dir, false);
      },
    },
    {
      label: "打开数据库目录",
      run: async () => {
        const info = await api.backups().catch(() => null);
        if (info && info.dir) api.reveal(info.dir, false);
      },
    },
    "-",
    { label: "刷新", run: () => { state.refreshTick += 1; } },
  ];
  openCtx(e.clientX, e.clientY, items);
}

const themeQuery = window.matchMedia ? window.matchMedia("(prefers-color-scheme: light)") : null;

function applyTheme(theme) {
  const mode = theme || "跟随系统";
  let resolved = mode === "浅色" ? "light" : mode === "深色" ? "dark" : null;
  if (!resolved) resolved = themeQuery && themeQuery.matches ? "light" : "dark";
  document.documentElement.dataset.theme = resolved;
}

onMounted(async () => {
  state.sideMini = localStorage.getItem("iib.sidebar.mini") === "1";
  await bootstrap();
  applyTheme(state.settings.theme);
  if (themeQuery && themeQuery.addEventListener) {
    themeQuery.addEventListener("change", () => applyTheme(state.settings.theme));
  }
  pollChanges();
  window.addEventListener("iib:data-changed", () => {
    loadAlbums();
    loadTags();
  });
  document.addEventListener("click", (e) => {
    if (!e.target.closest(".ctxmenu")) closeCtx();
  });
  document.addEventListener("keydown", (e) => {
    const typing = e.target.closest("input,textarea,select");
    if (e.key.toLowerCase() === "f" && !typing && !state.immersive.open && !state.detail.open && state.photos.length && ["timeline", "album", "folders"].includes(state.view)) {
      state.immersive = { open: true, items: state.photos, index: 0 };
    }
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "a" && !typing) {
      if (state.detail.open || state.immersive.open) return;
      e.preventDefault();
      state.selection = new Set(state.photos.map((p) => p.id));
      if (state.photos.length) toast(`已全选 ${state.photos.length} 张`);
    }
  });
});

watch(
  () => currentTabState(),
  () => syncActiveTab(),
  { deep: true }
);

watch(
  () => state.drawer,
  (open) => document.body.classList.toggle("drawer-open", open)
);

watch(
  () => state.view,
  () => {
    state.drawer = false;
  }
);

watch(
  () => state.settings.theme,
  (theme) => applyTheme(theme)
);

watch(
  () => state.settings.lang,
  (lang) => {
    state.lang = lang === "English" ? "en" : "zh";
  }
);
</script>

<template>
  <div class="app" :class="{ 'nav-mini': state.sideMini }">
    <Sidebar />
    <div class="main">
      <ViewTabs />
      <TopBar />
      <div class="content" @contextmenu="onPageCtx">
        <component :is="currentView" :key="viewKey" />
      </div>
    </div>

    <div class="drawer-mask" @click="state.drawer = false"></div>
    <nav class="bottom-nav">
      <button :class="{ on: state.view === 'timeline' }" @click="navigate({ view: 'timeline', q: '' })">◷ 时间线</button>
      <button :class="{ on: state.view === 'gallery' }" @click="navigate({ view: 'gallery', q: '' })">▦ 相册</button>
      <button :class="{ on: state.view === 'folders' }" @click="navigate({ view: 'folders', folderPath: '' })">▤ 文件夹</button>
      <button :class="{ on: state.view === 'tags' }" @click="navigate({ view: 'tags' })"># 标签</button>
      <button @click="state.drawer = true">☰ 更多</button>
    </nav>

    <BatchBar />
    <Immersive />
    <TiktokViewer />
    <Wd14Dialog />
    <DialogHost />
    <RuleEditor />
    <ContextMenu />
    <ToastHost />
  </div>
</template>

