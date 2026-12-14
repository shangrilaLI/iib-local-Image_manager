<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import AlbumCard from "../components/AlbumCard.vue";
import PhotoCard from "../components/PhotoCard.vue";
import { navigate, state, toast, uiPrompt } from "../store";
import { t } from "../i18n";
import { api } from "../api";
import { openAlbumMenu, refreshAlbums } from "../composables/albumActions";
import { makePhotoActions } from "../composables/photoActions";
import { useIsActiveTab } from "../composables/tabContext";

const sort = ref("recent");
const query = ref("");
const type = ref("all");
const loading = ref(true);
const isActiveTab = useIsActiveTab();
let loadedQ = "";
const searchPhotos = ref([]);
const searchLoading = ref(false);
const searchActions = makePhotoActions(() => searchPhotos.value, loadSearch);
const thumbSize = computed(() => { const n = Number(state.settings.thumb) || 256; return [256, 512, 1024].includes(n) ? n : 256; });
const gridStyle = computed(() => ({
  gridTemplateColumns: `repeat(auto-fill, minmax(${Number(state.settings.density) || 190}px, 1fr))`,
}));

async function loadSearch() {
  if (!state.q) {
    searchPhotos.value = [];
    return;
  }
  searchLoading.value = true;
  try {
    const data = await api.photos({
      q: state.q,
      album_scope: "all",
      limit: 500,
      sort: "taken_desc",
    });
    searchPhotos.value = data.items || [];
    state.photos = searchPhotos.value;
    loadedQ = state.q;
  } catch (err) {
    toast(err.message);
  } finally {
    searchLoading.value = false;
  }
}

const albums = computed(() => {
  let list = [...state.albums];
  if (type.value === "manual") list = list.filter((a) => a.kind !== "smart");
  if (type.value === "smart") list = list.filter((a) => a.kind === "smart");
  const q = query.value.trim().toLowerCase();
  if (q) list = list.filter((a) => a.name.toLowerCase().includes(q));
  if (sort.value === "name") list.sort((a, b) => a.name.localeCompare(b.name, "zh"));
  return list;
});

async function refresh() {
  loading.value = true;
  await refreshAlbums();
  loading.value = false;
}

async function createAlbum() {
  const name = await uiPrompt("新建相册", "", "相册名");
  if (!name) return;
  await api.createAlbum({ name });
  await refresh();
}

function onCtx(e, album) {
  openAlbumMenu(e, album);
}

function onDataChanged() {
  if (!isActiveTab()) return;
  if (state.view === "gallery") refresh();
}

onMounted(() => {
  refresh();
  loadSearch();
  window.addEventListener("iib:data-changed", onDataChanged);
});

watch(
  () => state.q,
  () => {
    if (!isActiveTab()) return;
    if (loadedQ === state.q) return;
    loadSearch();
  }
);

onUnmounted(() => window.removeEventListener("iib:data-changed", onDataChanged));
</script>

<template>
  <div>
    <div class="gallery-head">
      <div class="gh-top">
        <h1>{{ t('title.gallery', state.lang) }}</h1>
        <span class="meta">
          {{ state.albums.length }} 个相册 ·
          {{ state.albums.filter((a) => a.kind === "smart").length }} 个智能相册
        </span>
        <button class="btn" style="margin-left: auto" @click="state.ruleEditor = { open: true, album: null }">
          ◇ 智能相册
        </button>
        <button class="btn primary" @click="createAlbum">＋ 新建相册</button>
      </div>
      <div class="gh-tools">
        <input v-model="query" class="gal-search" placeholder="搜索相册名" />
        <select class="sselect" v-model="sort">
          <option value="recent">最近更新</option>
          <option value="name">名称</option>
        </select>
        <div class="seg">
          <button :class="{ on: type === 'all' }" @click="type = 'all'">全部</button>
          <button :class="{ on: type === 'manual' }" @click="type = 'manual'">手动</button>
          <button :class="{ on: type === 'smart' }" @click="type = 'smart'">智能</button>
        </div>
        <span class="meta" style="margin-left: auto">共 {{ albums.length }} 个 · 顶部搜索框可同时搜相册与图片</span>
      </div>
    </div>

    <template v-if="state.q">
      <div class="day"><b>匹配图片</b><span>{{ searchPhotos.length }} 张 · 范围：全部相册</span></div>
      <div v-if="searchPhotos.length" class="grid" :style="gridStyle">
        <PhotoCard
          v-for="p in searchPhotos"
          :key="p.id"
          :photo="p"
          :size="thumbSize"
          @open="searchActions.openPhoto"
          @dups="searchActions.showDups"
          @favorite="searchActions.favorite"
          @stars="searchActions.setStars"
          @ctx="searchActions.onCtx"
        />
      </div>
      <div v-else class="empty">
        {{ searchLoading ? "搜索中…" : `没有找到与“${state.q}”匹配的图片` }}
      </div>
    </template>

    <div v-else-if="loading" class="empty">加载中…</div>
    <div v-else-if="!albums.length" class="empty">
      还没有相册<br />
      <span style="font-size: 12.5px">点右上角「＋ 新建相册」开始</span>
      <div><button class="btn" style="margin-top: 12px" @click="createAlbum">＋ 新建相册</button></div>
    </div>
    <div v-else class="album-grid">
      <AlbumCard
        v-for="a in albums"
        :key="a.id"
        :album="a"
        @open="navigate({ view: 'album', albumId: a.id, albumName: a.name })"
        @ctx="onCtx"
      />
    </div>
  </div>
</template>
