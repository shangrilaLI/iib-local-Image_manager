<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import PhotoCard from "../components/PhotoCard.vue";
import { makePhotoActions } from "../composables/photoActions";
import { openFolderMenu } from "../composables/albumActions";
import { useIsActiveTab } from "../composables/tabContext";
import { loadAlbums, navigate, state, toast, uiChoose } from "../store";
import { t } from "../i18n";
import { api } from "../api";

const loading = ref(true);
const subdirs = ref([]);
const photos = ref([]);
const photosTotal = ref(0);
const photosCursor = ref("");
const loadingMore = ref(false);
const parent = ref(null);
const actions = makePhotoActions(() => photos.value, load);
const thumbSize = computed(() => { const n = Number(state.settings.thumb) || 256; return [256, 512, 1024].includes(n) ? n : 256; });
const isActiveTab = useIsActiveTab();
let loadedKey = "";
function folderKey() {
  return `${path.value}|${state.q}|${state.folderSort || "name_asc"}`;
}

const FOLDER_SORTS = [
  { value: "taken_desc", label: "时间 新→旧" },
  { value: "taken_asc", label: "时间 旧→新" },
  { value: "name_asc", label: "名称 A→Z" },
  { value: "name_desc", label: "名称 Z→A" },
  { value: "size_desc", label: "大小 大→小" },
  { value: "size_asc", label: "大小 小→大" },
];
const sortOpen = ref(false);
const sortWrap = ref(null);
const sortLabel = computed(
  () => FOLDER_SORTS.find((s) => s.value === (state.folderSort || "name_asc"))?.label || "名称 A→Z"
);
function setFolderSort(value) {
  state.folderSort = value;
  sortOpen.value = false;
}
function onDocClick(e) {
  if (sortOpen.value && sortWrap.value && !sortWrap.value.contains(e.target)) {
    sortOpen.value = false;
  }
}

const path = computed(() => state.folderPath || "");
const crumbs = computed(() => {
  if (!path.value) return [];
  const parts = path.value.split(/[\\/]/).filter(Boolean);
  const acc = [];
  return parts.map((p) => {
    acc.push(p);
    return { name: p, path: acc.join("\\") };
  });
});

async function load() {
  loading.value = true;
  try {
    const data = await api.folders(path.value);
    subdirs.value = data.items || [];
    parent.value = data.parent || null;
    photosTotal.value = data.photos_here || 0;
    if (state.q) {
      const params = { q: state.q, limit: 500, offset: 0, sort: state.folderSort || "name_asc" };
      if (path.value) {
        params.dir = path.value;
        params.dir_subtree = 1;
      }
      const photosData = await api.photos(params);
      photos.value = photosData.items || [];
      photosTotal.value = photos.value.length;
      state.photos = photos.value;
      loadedKey = folderKey();
    } else if (path.value) {
      const photosData = await api.photos({ dir: path.value, limit: 200, offset: 0, sort: state.folderSort || "name_asc" });
      photos.value = photosData.items || [];
      state.photos = photos.value;
      loadedKey = folderKey();
    } else {
      photos.value = [];
      photosCursor.value = "";
      state.photos = [];
    }
  } catch (err) {
    toast(err.message);
  } finally {
    loading.value = false;
  }
}

async function loadMore() {
  if (loadingMore.value || photos.value.length >= photosTotal.value) return;
  loadingMore.value = true;
  try {
    const data = await api.photos({
      dir: path.value,
      limit: 200,
      offset: photos.value.length,
      sort: state.folderSort || "name_asc",
    });
    photos.value = [...photos.value, ...(data.items || [])];
    state.photos = photos.value;
  } catch (err) {
    toast(err.message);
  } finally {
    loadingMore.value = false;
  }
}

function enter(p) {
  navigate({ view: "folders", folderPath: p });
  load();
}

async function addFolderToAlbum() {
  const albums = (await loadAlbums()).filter((a) => a.kind !== "smart");
  const album = await uiChoose(
    "整个文件夹加入哪个相册？",
    albums.map((a) => ({ label: a.name, hint: `${a.count} 张`, value: a }))
  );
  if (!album) return;
  const r = await api.addFolderToAlbum(album.id, { path: path.value, recursive: true });
  toast(r.matched ? `匹配 ${r.matched} 张，新增 ${r.added} 张` : "目录下没有已入库图片");
}

async function scanHere() {
  const r = await api.scan();
  toast(r.message || (r.already ? "扫描正在进行中" : "已开始扫描"));
}

function onDataChanged() {
  if (!isActiveTab()) return;
  if (state.view === "folders") load();
}

onMounted(() => {
  load();
  window.addEventListener("iib:data-changed", onDataChanged);
  document.addEventListener("click", onDocClick);
});

onUnmounted(() => {
  window.removeEventListener("iib:data-changed", onDataChanged);
  document.removeEventListener("click", onDocClick);
});

watch(
  () => state.q,
  () => {
    if (!isActiveTab()) return;
    if (loadedKey === folderKey()) return;
    load();
  }
);

watch(
  () => state.folderSort,
  () => {
    if (!isActiveTab() || state.view !== "folders") return;
    loadedKey = "";
    load();
  }
);
</script>

<template>
  <div>
    <div class="view-head">
      <h1>{{ t('title.folders', state.lang) }}</h1>
      <span class="meta">{{ path || "选择根目录进入" }}<template v-if="state.q"> · 搜索“{{ state.q }}”</template></span>
      <div class="acts">
        <div ref="sortWrap" class="sort-wrap">
          <button class="btn" title="排序方式" @click.stop="sortOpen = !sortOpen">⇅ {{ sortLabel }}</button>
          <div v-if="sortOpen" class="sort-pop" @click.stop>
            <button
              v-for="o in FOLDER_SORTS"
              :key="o.value"
              class="sort-item"
              :class="{ on: (state.folderSort || 'name_asc') === o.value }"
              @click="setFolderSort(o.value)"
            >{{ o.label }}</button>
          </div>
        </div>
        <button v-if="path" class="btn" @click="addFolderToAlbum">整个文件夹加入相册</button>
        <button v-if="path" class="btn" @click="scanHere">扫描此目录</button>
        <button v-if="parent" class="btn" @click="enter(parent === '.' ? '' : parent)">↑ 上一级</button>
        <button class="btn" @click="load">刷新</button>
      </div>
    </div>

    <div class="chipbar">
      <span class="chip" :class="{ on: !path }" @click="enter('')">根目录</span>
      <template v-for="c in crumbs" :key="c.path">
        <span style="color: var(--dim)">›</span>
        <span class="chip" :class="{ on: c.path === path }" @click="enter(c.path)">{{ c.name }}</span>
      </template>
    </div>

    <div v-if="loading" class="empty">加载中…</div>
    <template v-else>
      <div v-if="subdirs.length" class="album-grid" style="grid-template-columns: repeat(auto-fill, minmax(190px, 1fr))">
        <div v-for="d in subdirs" :key="d.path" class="album-card" @click="enter(d.path)" @contextmenu.prevent.stop="openFolderMenu($event, d.path, d.name)">
          <div class="ph">
          <svg viewBox="0 0 100 100" fill="none" stroke="currentColor" stroke-width="6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="M8 14 Q8 10 12 10 H48 L60 26 H86 Q90 26 90 30 V40 H94 Q97 40 96.5 43 L88 85 Q87 88 84 88 H12 Q8 88 8 84 Z" />
            <path d="M20 40 H90" />
            <path d="M20 40 L12 84" />
          </svg>
        </div>
          <div class="ac-veil"></div>
          <div class="ac-info"><b>{{ d.name }}</b><span>{{ d.count }} 张</span></div>
        </div>
      </div>

      <template v-if="path || state.q">
        <div class="day"><b>{{ state.q ? "搜索结果" : "本目录" }}</b><span>{{ state.q ? `${photos.length} 张 · 含子目录` : (photosTotal ? `${photos.length} / ${photosTotal} 张` : `${photos.length} 张`) }}</span></div>
        <div v-if="!photos.length" class="empty">这个目录下没有图片（子目录见上方）</div>
        <div
          v-else-if="state.layout === 'masonry'"
          class="masonry"
          :style="{ columnWidth: (Number(state.settings.density) || 190) + 'px' }"
        >
          <PhotoCard
            v-for="p in photos"
            :key="p.id"
            :photo="p"
            :size="thumbSize"
            @open="actions.openPhoto"
            @dups="actions.showDups"
            @favorite="actions.favorite"
            @stars="actions.setStars"
            @ctx="actions.onCtx"
          />
        </div>
        <div v-else class="grid" :style="{ gridTemplateColumns: `repeat(auto-fill, minmax(${Number(state.settings.density) || 190}px, 1fr))` }">
          <PhotoCard
            v-for="p in photos"
            :key="p.id"
            :photo="p"
            :size="thumbSize"
            @open="actions.openPhoto"
            @dups="actions.showDups"
            @favorite="actions.favorite"
            @stars="actions.setStars"
            @ctx="actions.onCtx"
          />
        </div>
        <div v-if="photos.length < photosTotal" class="load-more">
          <button class="btn" :disabled="loadingMore" @click="loadMore">
            {{ loadingMore ? "加载中…" : `加载更多（已显示 ${photos.length} / ${photosTotal}）` }}
          </button>
        </div>
      </template>
    </template>
  </div>
</template>
