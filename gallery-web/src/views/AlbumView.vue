<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import AlbumCard from "../components/AlbumCard.vue";
import PhotoCard from "../components/PhotoCard.vue";
import { makePhotoActions } from "../composables/photoActions";
import { useIsActiveTab } from "../composables/tabContext";
import {
  loadAlbums,
  navigate,
  state,
  toast,
  uiConfirm,
  uiForm,
  uiPrompt,
} from "../store";
import { api, downloadUrl } from "../api";
import { ALBUM_COLORS, fmtDate, humanSize } from "../utils";

const loading = ref(true);
const photos = ref([]);
const order = computed({
  get: () => state.albumOrders?.[state.layout] || "taken",
  set: (value) => {
    state.albumOrders = { ...state.albumOrders, [state.layout]: value };
    load();
  },
});
const actions = makePhotoActions(() => photos.value, load);
const isActiveTab = useIsActiveTab();
let loadedKey = "";
function albumKey() {
  return `${state.albumId}|${state.q}`;
}
const thumbSize = computed(() => { const n = Number(state.settings.thumb) || 256; return [256, 512, 1024].includes(n) ? n : 256; });
const gridStyle = computed(() => ({
  gridTemplateColumns: `repeat(auto-fill, minmax(${Number(state.settings.density) || 190}px, 1fr))`,
}));
const dragCtx = ref(null);

watch(
  () => state.q,
  () => {
    if (!isActiveTab()) return;
    if (!state.albumId) return;
    if (loadedKey === albumKey()) return;
    load();
  }
);

function dragStart(list, idx) {
  if (state.q || order.value !== "position") return;
  dragCtx.value = { list, idx };
}

async function dropAt(list, idx) {
  const ctx = dragCtx.value;
  if (!ctx || ctx.list !== list || ctx.idx === idx) return;
  const moved = list.splice(ctx.idx, 1)[0];
  list.splice(idx, 0, moved);
  dragCtx.value = null;
  photos.value = grouped.value.flatMap(([, items]) => items);
  try {
    await api.albumOrder(state.albumId, photos.value.map((p) => p.id));
  } catch (err) {
    toast(err.message);
  }
}

const album = computed(() => state.albums.find((a) => a.id === state.albumId) || null);
const children = computed(() => state.albums.filter((a) => String(a.parent_id) === String(state.albumId)));

const grouped = computed(() => {
  if (order.value !== "taken") return [["", photos.value]];
  const map = new Map();
  for (const p of photos.value) {
    const key = (p.taken_at || p.date || "").slice(0, 10) || "未知";
    if (!map.has(key)) map.set(key, []);
    map.get(key).push(p);
  }
  return [...map.entries()].sort((a, b) => (a[0] < b[0] ? 1 : -1));
});

const meta = computed(() => {
  const days = photos.value.map((p) => (p.taken_at || p.date || "").slice(0, 7)).filter(Boolean).sort();
  const size = photos.value.reduce((s, p) => s + (p.size || 0), 0);
  const cameras = [...new Set(photos.value.map((p) => p.camera).filter((c) => c && c !== "未知"))].slice(0, 2);
  return [
    `${photos.value.length} 张`,
    days.length ? `${days[0]} ~ ${days[days.length - 1]}` : "",
    size ? `约 ${humanSize(size)}` : "",
    cameras.join(" / "),
    album.value && album.value.subs ? `${album.value.subs} 个子相册` : "",
  ].filter(Boolean).join(" · ");
});

async function load() {
  loading.value = true;
  try {
    let data;
    if (state.q && album.value && album.value.kind === "smart") {
      // 智能相册没有 album_image 成员，先取规则结果再按关键词过滤
      const all = await api.albumPhotos(state.albumId, {
        limit: 500,
        order: order.value,
        collapse: state.settings.collapse ? 1 : 0,
      });
      const needle = state.q.toLowerCase();
      data = {
        items: (all.items || []).filter(
          (p) =>
            (p.name || "").toLowerCase().includes(needle) ||
            (p.tags || []).some((tag) => String(tag).toLowerCase().includes(needle))
        ),
      };
    } else if (state.q) {
      data = await api.photos({
        q: state.q,
        album_id: state.albumId,
        album_recursive: 1,
        limit: 500,
        sort: "taken_desc",
        collapse: state.settings.collapse ? 1 : 0,
      });
    } else {
      data = await api.albumPhotos(state.albumId, {
        limit: 500,
        order: order.value,
        collapse: state.settings.collapse ? 1 : 0,
      });
    }
    photos.value = data.items || [];
    state.photos = photos.value;
    loadedKey = albumKey();
  } catch (err) {
    toast(err.message);
  } finally {
    loading.value = false;
  }
}

async function reloadAlbums() {
  await loadAlbums();
}

async function exportAlbum() {
  const dest = await uiPrompt("导出到文件夹", (photos.value[0] || {}).dir || "", "目标目录", "会复制图片，不移动原文件");
  if (!dest) return;
  const r = await api.exportAlbum(state.albumId, dest);
  toast(`已复制 ${r.copied} 张${r.skipped ? `，跳过 ${r.skipped}` : ""}`);
}

function downloadAlbum() {
  window.open(downloadUrl([], state.albumId, (album.value && album.value.name) || "album"), "_blank");
}

async function setCover() {
  const first = photos.value[0];
  if (!first) return toast("相册里还没有图");
  await api.updateAlbum(state.albumId, { cover_image_id: first.id });
  toast("封面已更新");
  await reloadAlbums();
}

async function editAlbum() {
  if (!album.value) return;
  const form = await uiForm("编辑相册", [
    { key: "name", label: "名称", value: album.value.name },
    { key: "description", label: "描述", value: album.value.description || "" },
    { key: "color", label: "颜色", type: "color", value: album.value.color || "#4c9aff", options: ALBUM_COLORS },
    { key: "icon", label: "图标", type: "icon", value: album.value.icon || "▢" },
  ]);
  if (!form) return;
  await api.updateAlbum(state.albumId, form);
  toast("已保存");
  await reloadAlbums();
  load();
}

async function newSub() {
  const name = await uiPrompt("新建子相册", "", "名称");
  if (!name) return;
  await api.createAlbum({ name, parent_id: state.albumId });
  await reloadAlbums();
}

async function addFolder() {
  const guess = (photos.value[0] || {}).dir || (state.roots[0] || {}).path || "";
  const path = await uiPrompt("从文件夹添加", guess, "文件夹", "含子目录会全部加入");
  if (!path) return;
  const mode = await uiForm("包含子目录？", [
    { key: "recursive", label: "范围", type: "select", value: "1", options: [
      { value: "1", text: "包含所有子目录" },
      { value: "0", text: "只加当前目录" },
    ] },
  ]);
  if (!mode) return;
  const r = await api.addFolderToAlbum(state.albumId, { path, recursive: mode.recursive === "1" });
  toast(r.matched ? `匹配 ${r.matched} 张，新增 ${r.added} 张` : "目录下没有已入库图片");
  await load();
  await reloadAlbums();
}

async function removeAlbum() {
  if (!(await uiConfirm("删除相册", "只删分组，图片文件不受影响", { danger: true }))) return;
  await api.deleteAlbum(state.albumId);
  await reloadAlbums();
  navigate({ view: "gallery", albumId: null, albumName: "" });
}

function onDataChanged() {
  if (!isActiveTab()) return;
  if (state.view === "album" && state.albumId) load();
}

onMounted(async () => {
  await reloadAlbums();
  await load();
  window.addEventListener("iib:data-changed", onDataChanged);
});

onUnmounted(() => window.removeEventListener("iib:data-changed", onDataChanged));
</script>

<template>
  <div>
    <div class="album-head">
      <img v-if="album && album.cover" class="cover" :src="album.cover" :alt="album.name" />
      <div v-else class="ph">▦</div>
      <div class="album-titles" :data-tip="album && album.description ? album.description : ''">
        <h1>{{ album ? album.name : state.albumName || "相册" }}</h1>
        <div class="meta">{{ album && album.kind === "smart" ? "智能相册 · " : "" }}<template v-if="state.q">搜索“{{ state.q }}” · 范围：本相册及子相册 · </template>{{ meta }}</div>
      </div>
      <div class="acts">
        <button class="btn" @click="editAlbum">编辑</button>
        <button class="btn danger" @click="removeAlbum">删除</button>
        <select v-if="!state.q && (!album || album.kind !== 'smart')" class="sselect" v-model="order">
          <option value="taken">拍摄时间</option>
          <option value="added">加入时间</option>
          <option value="position">手动顺序</option>
        </select>
        <button class="btn" @click="setCover">用第一张当封面</button>
        <button v-if="photos.length && !state.settings.hideAlbumExport" class="btn" @click="downloadAlbum">⤓ 下载相册</button>
        <button v-if="photos.length && !state.settings.hideAlbumExport" class="btn" @click="exportAlbum">⇥ 导出到文件夹</button>
        <button class="btn" @click="newSub">＋ 子相册</button>
        <button class="btn" @click="addFolder">＋ 从文件夹添加</button>
        <button v-if="album && album.kind === 'smart'" class="btn" @click="state.ruleEditor = { open: true, album }">编辑规则</button>
        <button class="btn" @click="navigate({ view: 'gallery', albumId: null, albumName: '' })">← 全部相册</button>
      </div>
    </div>

    <div v-if="children.length" class="day"><b>子相册</b><span>{{ children.length }} 个</span></div>
    <div v-if="children.length" class="album-grid" style="grid-template-columns: repeat(auto-fill, minmax(200px, 1fr))">
      <AlbumCard
        v-for="c in children"
        :key="c.id"
        :album="c"
        @open="navigate({ view: 'album', albumId: c.id, albumName: c.name })"
      />
    </div>

    <div v-if="loading" class="empty">加载中…</div>
    <div v-else-if="!photos.length" class="empty">
      {{ state.q ? `没有找到与“${state.q}”匹配的图片` : "这个相册还没有图片" }}<br />
      <span style="font-size: 12.5px">去时间线勾选图片用底部批量条「加入相册」，或直接拖到左侧相册名上</span>
    </div>

    <template v-else>
      <div
        v-if="state.layout === 'masonry'"
        class="masonry"
        :style="{ columnWidth: (Number(state.settings.density) || 190) + 'px' }"
      >
        <PhotoCard
          v-for="(p, idx) in photos"
          :key="p.id"
          :photo="p"
          :size="thumbSize"
          @open="actions.openPhoto"
          @dups="actions.showDups"
          @favorite="actions.favorite"
          @stars="actions.setStars"
          @ctx="actions.onCtx"
          @dragstart="order === 'position' && dragStart(photos, idx)"
          @dragover.prevent
          @drop.prevent="order === 'position' && dropAt(photos, idx)"
        />
      </div>
      <div v-else-if="state.layout === 'grid'" class="grid" :style="gridStyle">
        <PhotoCard
          v-for="(p, idx) in photos"
          :key="p.id"
          :photo="p"
          :size="thumbSize"
          @open="actions.openPhoto"
          @dups="actions.showDups"
          @favorite="actions.favorite"
          @stars="actions.setStars"
          @ctx="actions.onCtx"
          @dragstart="order === 'position' && dragStart(photos, idx)"
          @dragover.prevent
          @drop.prevent="order === 'position' && dropAt(photos, idx)"
        />
      </div>
      <div v-for="[day, items] in state.layout === 'timeline' ? grouped : []" :key="day">
        <div v-if="day" class="day"><b>{{ fmtDate(day) }}</b><span>{{ items.length }} 张</span></div>
        <div class="grid" :style="gridStyle">
          <div
            v-for="(p, idx) in items"
            :key="p.id"
            :style="{ cursor: order === 'position' ? 'grab' : '' }"
            @dragstart="dragStart(items, idx)"
            @dragover.prevent
            @drop.prevent="dropAt(items, idx)"
          >
            <PhotoCard
              :photo="p"
              :size="thumbSize"
              @open="actions.openPhoto"
              @dups="actions.showDups"
              @favorite="actions.favorite"
              @stars="actions.setStars"
              @ctx="actions.onCtx"
            />
          </div>
        </div>
      </div>
    </template>
  </div>
</template>

