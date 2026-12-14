<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import PhotoCard from "../components/PhotoCard.vue";
import AlbumCard from "../components/AlbumCard.vue";
import {
  clearSelection,
  loadAlbums,
  loadRoots,
  loadTags,
  navigate,
  openCtx,
  state,
  toast,
  uiChoose,
  uiConfirm,
  uiPrompt,
  uiTagPicker,
} from "../store";
import { t } from "../i18n";
import { api } from "../api";
import { HUE_NAMES, fmtDate } from "../utils";
import { runWd14 } from "../composables/photoActions";
import { useIsActiveTab } from "../composables/tabContext";

const loading = ref(true);
const nextCursor = ref(null);
const total = ref(0);
const showDuplicates = ref(null);
const searchAlbums = ref([]);
const sort = ref(state.sort || "taken_desc");
const isActiveTab = useIsActiveTab();
let loadedKey = "";
function queryKey() {
  return JSON.stringify({ q: state.q, f: state.filters, sort: sort.value });
}

const formats = ["JPEG", "PNG", "HEIC", "TIFF", "WEBP", "AVIF", "GIF", "BMP", "JXL", "RAW", "MP4", "MOV", "WEBM", "MKV"];

const thumbSize = computed(() => { const n = Number(state.settings.thumb) || 256; return [256, 512, 1024].includes(n) ? n : 256; });
const gridStyle = computed(() => ({
  gridTemplateColumns: `repeat(auto-fill, minmax(${Number(state.settings.density) || 190}px, 1fr))`,
}));

const grouped = computed(() => {
  const map = new Map();
  const byMonth = state.settings.bucket === "月";
  for (const p of state.photos) {
    const raw = (p.taken_at || p.date || "").slice(0, 10);
    const key = byMonth ? raw.slice(0, 7) : raw || "未知";
    if (!map.has(key)) map.set(key, []);
    map.get(key).push(p);
  }
  return [...map.entries()].sort((a, b) => (a[0] < b[0] ? 1 : -1));
});

function params(cursor = "") {
  const f = state.filters;
  return {
    q: state.q,
    root: f.root,
    dir: f.dir,
    format: f.format,
    camera: f.camera,
    tag: f.tag,
    album_id: f.album_id,
    album_scope: f.album_scope || "",
    album_recursive: f.album_recursive ? 1 : "",
    dir_subtree: f.dir_subtree ? 1 : "",
    date_from: f.date_from,
    date_to: f.date_to,
    favorite: f.favorite ? 1 : "",
    min_stars: f.min_stars || "",
    hue: f.hue,
    ratio: f.ratio,
    min_size: f.min_size,
    max_size: f.max_size,
    sort: sort.value,
    collapse: state.collapse ? 1 : "",
    limit: 200,
    cursor,
  };
}

async function load() {
  loading.value = true;
  try {
    const result = await api.photos(params());
    state.photos = result.items || [];
    nextCursor.value = result.next_cursor || null;
    loadedKey = queryKey();
    if (state.q) {
      const searched = await api.search({ q: state.q, limit: 1 }).catch(() => null);
      searchAlbums.value = searched ? searched.albums || [] : [];
    } else {
      searchAlbums.value = [];
    }
  } catch (err) {
    toast(err.message);
  } finally {
    loading.value = false;
  }
}

const loadingMore = ref(false);

async function loadMore() {
  if (!isActiveTab() || !nextCursor.value || loadingMore.value) return;
  loadingMore.value = true;
  try {
    const data = await api.photos(params(nextCursor.value));
    state.photos = [...state.photos, ...(data.items || [])];
    nextCursor.value = data.next_cursor || null;
  } catch (err) {
    toast(err.message);
  } finally {
    loadingMore.value = false;
  }
}

const sentinel = ref(null);

function setupInfiniteScroll() {
  const rootEl = document.querySelector(".content");
  if (!rootEl || !sentinel.value) return;
  const io = new IntersectionObserver(
    (entries) => {
      if (entries.some((e) => e.isIntersecting)) loadMore();
    },
    { root: rootEl, rootMargin: "400px 0px" }
  );
  io.observe(sentinel.value);
  observer = io;
}

let observer = null;

function openPhoto(p) {
  const index = state.photos.findIndex((x) => x.id === p.id);
  state.detail = { open: true, items: state.photos, index: Math.max(0, index) };
}

async function showDups(p) {
  const data = await api.duplicatesOf(p.id);
  if (!data.items || !data.items.length) return toast("没有重复项");
  state.detail = { open: true, items: data.items, index: 0 };
}

async function favorite(p) {
  p.favorite = !p.favorite;
  await api.rating({ ids: [p.id], favorite: p.favorite });
}

async function setStars(p, n) {
  p.stars = p.stars === n ? 0 : n;
  await api.rating({ ids: [p.id], stars: p.stars });
}

async function editTags(p) {
  const tags = await loadTags();
  const typeOf = Object.fromEntries(tags.map((t) => [t.name, t.type]));
  const custom = (p.tags || []).filter((n) => ["custom", "ai"].includes(typeOf[n]));
  const system = (p.tags || []).filter((n) => typeOf[n] !== "custom");
  const res = await uiTagPicker("编辑标签", tags, custom, system);
  if (!res) return;
  const chosen = new Set(res.names || []);
  const current = new Set(custom);
  const add = [...chosen].filter((n) => !current.has(n));
  const remove = [...new Set([...current].filter((n) => !chosen.has(n)).concat(res.removed || []))];
  if (!add.length && !remove.length) return;
  await api.batch({ ids: [p.id], add_tags: add, remove_tags: remove });
  toast("标签已更新");
  await load();
}

function photoMenu(p) {
  return [
    { label: "打开", run: () => openPhoto(p) },
    { label: p.favorite ? "取消收藏" : "收藏", run: () => favorite(p) },
    { label: "编辑标签…", run: () => editTags(p) },
    { label: "WD14 反推标签…", run: () => runWd14(p) },
    {
      label: "加入相册…",
      run: async () => {
        const albums = (await loadAlbums()).filter((a) => a.kind !== "smart");
        const album = await uiChoose(
          "加入哪个相册？",
          albums.map((a) => ({ label: a.name, hint: `${a.count} 张`, value: a }))
        );
        if (!album) return;
        const r = await api.addAlbumMembers(album.id, [p.id]);
        if (!r.added) {
          toast("加入失败：图片索引可能已变化，请刷新后重试");
          window.dispatchEvent(new CustomEvent("iib:data-changed"));
          return;
        }
        toast(`已加入「${album.name}」`);
      },
    },
    "-",
    {
      label: "重命名…",
      run: async () => {
        const name = await uiPrompt("重命名文件", p.name, "文件名");
        if (!name || name === p.name) return;
        await api.rename({ id: p.id, name });
        toast("已重命名");
        await load();
      },
    },
    {
      label: "移动到…",
      run: async () => {
        const dest = await uiPrompt("移动到文件夹", p.dir, "目 录");
        if (!dest || dest === p.dir) return;
        await api.move({ ids: [p.id], dest });
        toast("已移动");
        await load();
      },
    },
    { label: "复制路径", run: () => navigator.clipboard?.writeText(p.path) },
    { label: "打开所在文件夹", run: () => api.reveal(p.path) },
    "-",
    {
      label: "移到回收站",
      danger: true,
      run: async () => {
        if (!(await uiConfirm("移到回收站", "可以在回收站恢复", { danger: true }))) return;
        await api.recyclePhotos({ ids: [p.id] });
        toast("已移入回收站");
        await load();
      },
    },
  ];
}

function onCtx(e, p) {
  openCtx(e.clientX, e.clientY, photoMenu(p));
}

async function saveSmartAlbum() {
  const f = state.filters;
  const rule = {};
  if (f.camera) rule.camera = [f.camera];
  if (f.format) rule.formats = [f.format];
  if (f.tag) rule.tags = [f.tag];
  if (f.hue) rule.hue = [+f.hue];
  if (f.min_stars) rule.rating = { min_stars: +f.min_stars };
  if (f.favorite) rule.rating = { ...(rule.rating || {}), favorite: true };
  if (f.date_from || f.date_to) rule.date = { from: f.date_from || null, to: f.date_to || null };
  if (f.ratio) rule.size = { ratio: f.ratio };
  if (!Object.keys(rule).length) return toast("先设置一些筛选条件");
  const name = await uiPrompt("保存为智能相册", "我的筛选", "名称");
  if (!name) return;
  await api.createAlbum({ name, kind: "smart", rule });
  await loadAlbums();
  toast("已保存智能相册");
}

const sizePreset = computed(() => {
  const f = state.filters;
  const min = Number(f.min_size) || 0;
  const max = Number(f.max_size) || 0;
  if (!min && !max) return "";
  if (max && max <= 1024 * 1024) return "small";
  if (min >= 10 * 1024 * 1024) return "large";
  return "medium";
});

function applySizePreset(value) {
  if (!value) {
    state.filters.min_size = "";
    state.filters.max_size = "";
  } else if (value === "small") {
    state.filters.min_size = "";
    state.filters.max_size = String(1024 * 1024);
  } else if (value === "medium") {
    state.filters.min_size = String(1024 * 1024);
    state.filters.max_size = String(10 * 1024 * 1024);
  } else {
    state.filters.min_size = String(10 * 1024 * 1024);
    state.filters.max_size = "";
  }
}

function clearFilters() {
  Object.keys(state.filters).forEach((k) => {
    state.filters[k] = k === "min_stars" ? 0 : k === "favorite" ? false : "";
  state.searchScope = "";
  });
}

function applyPreset(days) {
  const today = new Date();
  const from = days === "year" ? new Date(today.getFullYear(), 0, 1) : new Date(today.getTime() - Number(days) * 86400000);
  const iso = (d) => d.toISOString().slice(0, 10);
  state.filters.date_from = iso(from);
  state.filters.date_to = iso(today);
}

async function scanNow() {
  const r = await api.scan();
  if (r.message) return toast(r.message);
  toast(r.already ? "扫描正在进行中" : "已开始扫描");
}

function onDataChanged() {
  if (!isActiveTab()) return;
  if (state.view === "timeline") load();
}

onMounted(async () => {
  await Promise.all([loadRoots(), loadAlbums(), loadTags()]);
  await load();
  window.addEventListener("iib:data-changed", onDataChanged);
  setupInfiniteScroll();
});

onUnmounted(() => {
  window.removeEventListener("iib:data-changed", onDataChanged);
  if (observer) observer.disconnect();
});

watch(
  () => [state.view, state.q, state.filters, sort.value],
  () => {
    if (!isActiveTab()) return;
    if (state.view !== "timeline") return;
    if (loadedKey === queryKey()) return;
    load();
  },
  { deep: true }
);
</script>

<template>
  <div>
    <div class="view-head">
      <h1>{{ state.q ? t('title.search', state.lang) : t('title.timeline', state.lang) }}</h1>
      <span class="meta">
        {{ state.q ? `“${state.q}” · ` : "" }}{{ state.photos.length }} 张
        <template v-if="state.filters.root"> · 来源：{{ state.filters.root }}</template>
        <template v-if="state.searchScope"> · 范围：{{ state.searchScope }}</template>
      </span>
      <div class="acts"><button class="btn" @click="scanNow">扫描新图片</button></div>
    </div>

    <section v-if="state.q && searchAlbums.length" style="padding-bottom: 8px">
      <div class="day"><b>相册</b><span>{{ searchAlbums.length }} 个匹配</span></div>
      <div class="album-grid" style="grid-template-columns: repeat(auto-fill, minmax(200px, 1fr))">
        <AlbumCard
          v-for="a in searchAlbums"
          :key="a.id"
          :album="a"
          :q="state.q"
          @open="navigate({ view: 'album', albumId: a.id, albumName: a.name })"
        />
      </div>
    </section>

    <div class="chipbar">
      <span class="chip" :class="{ on: state.filters.root }">来源
        <select v-model="state.filters.root">
          <option value="">全部</option>
          <option v-for="r in state.roots.filter((x) => !x.disabled)" :key="r.path" :value="r.path">{{ r.name }}</option>
        </select>
      </span>
      <span class="chip" :class="{ on: state.filters.format }">格式
        <select v-model="state.filters.format">
          <option value="">全部</option>
          <option v-for="f in formats" :key="f" :value="f">{{ f }}</option>
        </select>
      </span>
      <span class="chip" :class="{ on: state.filters.camera }">设备
        <select v-model="state.filters.camera">
          <option value="">全部</option>
          <option v-for="c in state.cameras" :key="c" :value="c">{{ c }}</option>
        </select>
      </span>
      <span class="chip" :class="{ on: state.filters.tag }">标签
        <select v-model="state.filters.tag">
          <option value="">全部</option>
          <option v-for="t in state.tags.filter((x) => x.type === 'custom')" :key="t.name" :value="t.name">{{ t.name }}</option>
        </select>
      </span>
      <span class="chip" :class="{ on: state.filters.album_id }">相册
        <select v-model="state.filters.album_id">
          <option value="">全部</option>
          <option v-for="a in state.albums" :key="a.id" :value="a.id">{{ a.name }}</option>
        </select>
      </span>
      <span class="chip" :class="{ on: state.filters.min_stars }">星级
        <select v-model.number="state.filters.min_stars">
          <option :value="0">不限</option>
          <option v-for="n in [5, 4, 3, 2, 1]" :key="n" :value="n">≥ {{ n }} 星</option>
        </select>
      </span>
      <span class="chip" :class="{ on: state.filters.favorite }" @click="state.filters.favorite = !state.filters.favorite">♥ 仅收藏</span>
      <span class="chip" :class="{ on: state.filters.ratio }">比例
        <select v-model="state.filters.ratio">
          <option value="">不限</option>
          <option value="landscape">横图</option>
          <option value="portrait">竖图</option>
          <option value="square">方图</option>
        </select>
      </span>
      <span class="chip" :class="{ on: state.filters.min_size || state.filters.max_size }">大小
        <select :value="sizePreset" @change="applySizePreset($event.target.value)">
          <option value="">不限</option>
          <option value="small">&lt; 1 MB</option>
          <option value="medium">1 – 10 MB</option>
          <option value="large">&gt; 10 MB</option>
        </select>
      </span>
      <span class="chip" :class="{ on: state.filters.date_from || state.filters.date_to }">日期
        <input type="date" v-model="state.filters.date_from" />
        ~
        <input type="date" v-model="state.filters.date_to" />
        <i class="preset" @click="applyPreset(30)">30天</i>
        <i class="preset" @click="applyPreset(90)">90天</i>
        <i class="preset" @click="applyPreset('year')">今年</i>
      </span>
      <span class="chip" :class="{ on: state.filters.hue !== '' }">颜色
        <i
          v-for="(name, i) in HUE_NAMES"
          :key="name"
          class="hue"
          :class="{ on: String(state.filters.hue) === String(i) }"
          :title="name"
          :style="{ background: ['#d9483b','#e8873a','#e3c53f','#5aa85a','#3fb3b3','#4a7fd4','#8b5cd6','#d96a9c','#8a6242','#2b2f36','#d8dde5','#7d8794'][i] }"
          @click="state.filters.hue = String(state.filters.hue) === String(i) ? '' : String(i)"
        ></i>
      </span>
      <span class="chip">排序
        <select v-model="sort">
          <option value="taken_desc">拍摄时间 ↓</option>
          <option value="taken_asc">拍摄时间 ↑</option>
          <option value="added_desc">加入时间 ↓</option>
          <option value="name_asc">文件名</option>
          <option value="size_desc">大小 ↓</option>
          <option value="stars_desc">星级 ↓</option>
        </select>
      </span>
      <span class="chip" :class="{ on: state.collapse }" @click="state.collapse = !state.collapse">折叠重复</span>
      <span class="chip" @click="saveSmartAlbum">存为智能相册</span>
      <span class="chip" @click="clearFilters">清空筛选 ✕</span>
    </div>

    <div v-if="loading" class="empty">加载中…</div>
    <div v-else-if="!state.photos.length && state.q" class="empty">
      没有找到相关内容<br />
      <span style="font-size: 12.5px">支持文件名、相册名、标签、设备</span>
    </div>
    <div v-else-if="!state.photos.length" class="empty">
      还没有图片<br />
      <span style="font-size: 12.5px">先登记一个文件夹，扫描后图片会出现在这里</span>
      <div><button class="btn" style="margin-top: 12px" @click="navigate({ view: 'settings' })">去设置添加根目录</button></div>
    </div>

    <template v-else>
      <div v-if="state.layout === 'masonry'" class="masonry" :style="{ columnWidth: (Number(state.settings.density) || 190) + 'px' }">
        <PhotoCard v-for="p in state.photos" :key="p.id" :photo="p" :size="thumbSize" @open="openPhoto" @dups="showDups" @favorite="favorite" @stars="setStars" @ctx="onCtx" />
      </div>
      <div v-else-if="state.layout === 'grid'" class="grid" :style="gridStyle">
        <PhotoCard v-for="p in state.photos" :key="p.id" :photo="p" :size="thumbSize" @open="openPhoto" @dups="showDups" @favorite="favorite" @stars="setStars" @ctx="onCtx" />
      </div>
      <template v-else>
        <div v-for="[day, items] in grouped" :key="day">
          <div class="day"><b>{{ fmtDate(day) }}</b><span>{{ items.length }} 张</span></div>
          <div class="grid" :style="gridStyle">
            <PhotoCard v-for="p in items" :key="p.id" :photo="p" :size="thumbSize" @open="openPhoto" @dups="showDups" @favorite="favorite" @stars="setStars" @ctx="onCtx" />
          </div>
        </div>
      </template>
      <div ref="sentinel" style="height: 1px"></div>
      <div v-if="loadingMore" class="empty" style="padding: 16px 0">加载更多…</div>
      <div v-else-if="!nextCursor && state.photos.length" class="empty" style="padding: 16px 0; font-size: 12px">
        已经到底了
      </div>
    </template>
  </div>
</template>
