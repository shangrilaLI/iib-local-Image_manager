<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import { loadAlbums, loadTags, navigate, state, toast, uiChoose, uiTagPicker } from "../store";
import { api, fileUrl } from "../api";
import { runWd14 } from "../composables/photoActions";
import { humanSize } from "../utils";

const current = computed(() => state.detail.items[state.detail.index] || null);
const tagMeta = computed(() => Object.fromEntries((state.tags || []).map((t) => [t.name, t])));
const detail = ref(null);
const rawMode = ref(false);
const zoom = ref(1);
const panX = ref(0);
const panY = ref(0);
const dragging = ref(false);
const dragged = ref(false);
let dragStart = { x: 0, y: 0, px: 0, py: 0 };
const stageEl = ref(null);
const panEl = ref(null);
const baseDims = ref(null);
const imgEl = ref(null);
const zoomBounds = computed(() => {
  const a = Number(state.settings.zoomMin) || 100;
  const b = Number(state.settings.zoomMax) || 500;
  return [Math.max(0.25, Math.min(a, b) / 100), Math.max(Math.max(a, b) / 100, 0.5)];
});
const imgSrc = computed(() => {
  if (!current.value) return "";
  const base = fileUrl(current.value.id);
  return state.settings.fastview && !rawMode.value ? `${base}?max=1600` : base;
});

const albumsOf = computed(() => detail.value?.albums || []);
const fillMode = computed(() => (state.settings.fill === "铺满裁切" ? "cover" : "contain"));

function close() {
  state.detail.open = false;
}

function openAlbum(a) {
  close();
  navigate({ view: "album", albumId: a.id, albumName: a.name });
}

function openTiktok() {
  state.immersive = {
    open: true,
    items: state.detail.items,
    index: state.detail.index,
  };
  state.detail.open = false;
}
function step(delta) {
  const n = state.detail.items.length;
  if (!n) return;
  state.detail.index = (state.detail.index + delta + n) % n;
}

async function loadDetail() {
  const p = current.value;
  detail.value = null;
  if (!p) return;
  try {
    const fresh = await api.photo(p.id);
    Object.assign(p, fresh);
    detail.value = fresh;
  } catch (err) {
    /* 忽略 */
  }
}

async function toggleFav() {
  const p = current.value;
  if (!p) return;
  p.favorite = !p.favorite;
  try {
    await api.rating({ ids: [p.id], favorite: p.favorite });
  } catch (err) {
    p.favorite = !p.favorite;
    toast(err.message);
  }
}
async function cycleStars() {
  const p = current.value;
  if (!p) return;
  const prev = p.stars || 0;
  p.stars = (prev + 1) % 6;
  try {
    await api.rating({ ids: [p.id], stars: p.stars });
  } catch (err) {
    p.stars = prev;
    toast(err.message);
  }
}
async function editTags() {
  const p = current.value;
  if (!p) return;
  const tags = await loadTags();
  const typeOf = Object.fromEntries(tags.map((t) => [t.name, t.type]));
  const all = p.tags || [];
  const custom = all.filter((n) => ["custom", "ai"].includes(typeOf[n]));
  const system = all.filter((n) => !["custom", "ai"].includes(typeOf[n]));
  const res = await uiTagPicker("编辑标签", tags, custom, system);
  if (!res) return;
  const chosen = new Set(res.names || []);
  const cur = new Set(custom);
  const add = [...chosen].filter((n) => !cur.has(n));
  const remove = [...new Set([...cur].filter((n) => !chosen.has(n)).concat(res.removed || []))];
  if (!add.length && !remove.length) return;
  await api.batch({ ids: [p.id], add_tags: add, remove_tags: remove });
  toast("标签已更新");
  await loadTags();
  await loadDetail();
}

async function addToAlbum() {
  const p = current.value;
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
  await loadAlbums();
  window.dispatchEvent(new CustomEvent("iib:data-changed"));
  await loadDetail();
}
async function recycle() {
  const p = current.value;
  if (!p) return;
  await api.recyclePhotos({ ids: [p.id] });
  toast("已移入回收站");
  await loadAlbums();
  window.dispatchEvent(new CustomEvent("iib:data-changed"));
  state.detail.items.splice(state.detail.index, 1);
  if (!state.detail.items.length) return close();
  state.detail.index = state.detail.index % state.detail.items.length;
}
async function similar() {
  const p = current.value;
  if (!p) return;
  try {
    const data = await api.similar(p.id);
    const items = (data.items || []).filter((x) => Number(x.id) !== Number(p.id));
    if (!items.length) return toast("没有相似图片");
    state.detail = { open: true, index: 0, items };
    await loadDetail();
  } catch (err) {
    toast(err.message || "相似检索失败");
  }
}

function measure() {
  const img = imgEl.value;
  const area = stageEl.value;
  if (!img || !area) return null;
  const baseW = img.offsetWidth;
  const baseH = img.offsetHeight;
  if (!baseW || !baseH) return null;
  baseDims.value = {
    baseW,
    baseH,
    areaW: area.clientWidth,
    areaH: area.clientHeight,
    offsetX: img.offsetLeft + baseW / 2 - area.clientWidth / 2,
    offsetY: img.offsetTop + baseH / 2 - area.clientHeight / 2,
  };
  return baseDims.value;
}

function dims() {
  return baseDims.value || measure();
}

function clampPan() {
  const d = dims();
  if (!d) return;
  const maxX = Math.max(0, (d.baseW * zoom.value - d.areaW) / 2);
  const maxY = Math.max(0, (d.baseH * zoom.value - d.areaH) / 2);
  panX.value = Math.max(-maxX - d.offsetX, Math.min(maxX - d.offsetX, panX.value));
  panY.value = Math.max(-maxY - d.offsetY, Math.min(maxY - d.offsetY, panY.value));
}

function applyPan() {
  if (panEl.value) {
    panEl.value.style.transform = `translate3d(${panX.value}px, ${panY.value}px, 0)`;
  }
}

function resetView() {
  zoom.value = 1;
  panX.value = 0;
  panY.value = 0;
  applyPan();
}

function onImageLoad() {
  baseDims.value = null;
  measure();
  if (zoom.value > 1) clampPan();
  applyPan();
}

function onWheel(e) {
  if (!current.value || current.value.is_video) return;
  const d = dims();
  if (!d) return;
  const rect = stageEl.value.getBoundingClientRect();
  const point = {
    x: e.clientX - rect.left - d.areaW / 2,
    y: e.clientY - rect.top - d.areaH / 2,
  };
  const [min, max] = zoomBounds.value;
  const px =
    e.deltaMode === 1 ? e.deltaY * 16 : e.deltaMode === 2 ? e.deltaY * d.areaH : e.deltaY;
  const step = Math.max(-0.5, Math.min(0.5, px * 0.003));
  const factor = Math.exp(-step);
  const next = Math.max(min, Math.min(max, zoom.value * factor));
  const k = next / zoom.value;
  const qx = point.x - d.offsetX;
  const qy = point.y - d.offsetY;
  zoom.value = next;
  if (next <= 1) {
    panX.value = 0;
    panY.value = 0;
  } else {
    panX.value = qx - (qx - panX.value) * k;
    panY.value = qy - (qy - panY.value) * k;
    clampPan();
  }
  applyPan();
}

function onPointerDown(e) {
  if (e.button !== 0 || zoom.value <= 1) return;
  e.preventDefault();
  e.stopPropagation();
  dragging.value = true;
  dragged.value = false;
  dragStart = { x: e.clientX - panX.value, y: e.clientY - panY.value };
  window.addEventListener("pointermove", onPointerMove);
  window.addEventListener("pointerup", onPointerUp);
}

function onPointerMove(e) {
  if (!dragging.value) return;
  const nx = e.clientX - dragStart.x;
  const ny = e.clientY - dragStart.y;
  if (Math.abs(nx - panX.value) > 3 || Math.abs(ny - panY.value) > 3) dragged.value = true;
  panX.value = nx;
  panY.value = ny;
  applyPan();
}

function onPointerUp() {
  if (!dragging.value) return;
  dragging.value = false;
  window.removeEventListener("pointermove", onPointerMove);
  window.removeEventListener("pointerup", onPointerUp);
  clampPan();
  applyPan();
}

function onImageClick() {
  if (dragged.value) {
    dragged.value = false;
    return;
  }
  if (zoom.value !== 1) {
    resetView();
    return;
  }
  if (state.settings.clickToNext !== false) step(1);
}

function onKey(e) {
  if (!state.detail.open) return;
  if (e.key === "Escape") close();
  if (e.key === "ArrowRight" || e.key === "ArrowDown" || e.key === " ") {
    e.preventDefault();
    step(1);
  }
  if (e.key === "ArrowLeft" || e.key === "ArrowUp") {
    e.preventDefault();
    step(-1);
  }
  if (e.key.toLowerCase() === "l") toggleFav();
  if (/^[1-5]$/.test(e.key)) {
    const p = current.value;
    if (!p) return;
    p.stars = Number(e.key);
    api.rating({ ids: [p.id], stars: p.stars });
  }
}

watch(() => state.detail.open, (open) => {
  resetView();
  baseDims.value = null;
  if (open) loadDetail();
});
watch(() => state.detail.index, () => {
  rawMode.value = false;
  resetView();
  baseDims.value = null;
  if (state.detail.open) loadDetail();
});

function onResize() {
  baseDims.value = null;
  if (state.detail.open) {
    measure();
    if (zoom.value > 1) clampPan();
    applyPan();
  }
}

onMounted(() => {
  document.addEventListener("keydown", onKey);
  window.addEventListener("resize", onResize);
});
onUnmounted(() => {
  document.removeEventListener("keydown", onKey);
  window.removeEventListener("resize", onResize);
  window.removeEventListener("pointermove", onPointerMove);
  window.removeEventListener("pointerup", onPointerUp);
});
</script>

<template>
  <div class="immersive" :class="{ open: state.detail.open && current }">
    <div v-if="current" ref="stageEl" class="stage">
      <span class="counter">{{ state.detail.index + 1 }} / {{ state.detail.items.length }}</span>
      <video
        v-if="current.is_video"
        :src="fileUrl(current.id)"
        controls
        autoplay
        :style="{ maxWidth: '100%', maxHeight: 'calc(100vh - 36px)', objectFit: fillMode }"
      ></video>
      <div v-else ref="panEl" class="img-pan" :class="{ dragging }">
        <img
          ref="imgEl"
          :src="imgSrc"
          :alt="current.name"
          draggable="false"
          :style="{
            objectFit: fillMode,
            transform: `scale3d(${zoom}, ${zoom}, 1)`,
            cursor: zoom > 1 ? (dragging ? 'grabbing' : 'grab') : 'zoom-in',
            touchAction: zoom > 1 ? 'none' : 'auto',
          }"
          @click="onImageClick"
          @wheel.prevent="onWheel"
          @pointerdown="onPointerDown"
          @load="onImageLoad"
          @dragstart.prevent
        />
      </div>
      <span v-if="zoom !== 1" class="zoom-badge">{{ Math.round(zoom * 100) }}%</span>
      <div class="float-actions">
        <button class="fbtn" :class="{ on: current.favorite }" title="收藏 L" @click="toggleFav">{{ current.favorite ? "♥" : "♡" }}</button>
        <button class="fbtn" title="星级" @click="cycleStars">★</button>
        <button class="fbtn" title="关闭 Esc" @click="close">✕</button>
      </div>
      <button class="navbtn l" @click="step(-1)">‹</button>
      <button class="navbtn r" @click="step(1)">›</button>
    </div>

    <aside v-if="current" class="info">
      <div class="info-scroll">
      <h3>{{ current.name }}</h3>
      <div class="sub2">
        {{ (current.taken_at || current.date || "").replace("T", " ") }} ·
        {{ current.camera || "未知设备" }}
      </div>

      <dl class="kv">
        <dt>拍摄</dt><dd>{{ (current.taken_at || "").replace("T", " ") || "—" }}</dd>
        <dt>设备</dt><dd>{{ current.camera || "—" }}</dd>
        <dt>镜头</dt><dd>{{ current.lens || "—" }}</dd>
        <dt>曝光</dt><dd>{{ current.exposure || "—" }}</dd>
        <dt>尺寸</dt><dd>{{ current.width || "—" }} × {{ current.height || "—" }}</dd>
        <dt>格式</dt><dd>{{ current.format || "—" }}</dd>
        <dt>大小</dt><dd>{{ humanSize(current.size) }}</dd>
        <dt>路径</dt><dd>{{ current.path }}</dd>
      </dl>

      <div v-if="albumsOf.length" style="margin-top: 12px">
        <div class="k" style="color: var(--dim); font-size: 12px; margin-bottom: 6px">所属相册</div>
        <div class="tagrow" style="margin-top: 0">
          <span
            v-for="a in albumsOf"
            :key="a.id"
            class="tag album-link"
            :title="`打开相册「${a.name}」`"
            @click.stop="openAlbum(a)"
          >
            {{ a.icon || "▢" }} {{ a.name }}
          </span>
        </div>
      </div>

      <div class="tagrow" title="点击编辑标签" style="cursor: pointer" @click="editTags">
        <span
          v-for="tg in current.tags || []"
          :key="tg"
          class="tag"
          :style="{ borderColor: (tagMeta[tg] || {}).color || '' }"
        >
          <i v-if="(tagMeta[tg] || {}).icon" :style="{ fontStyle: 'normal', color: (tagMeta[tg] || {}).color || 'inherit' }">
            {{ (tagMeta[tg] || {}).icon }}
          </i>
          {{ tg }}
        </span>
        <span v-if="!(current.tags || []).length" class="tag" style="opacity: 0.6">无标签</span>
      </div>

      </div>

      <div class="info-actions">
        <div class="act-row">
          <button class="btn act-fav" :title="current.favorite ? '取消收藏' : '收藏'" @click="toggleFav">{{ current.favorite ? "♥ 已收藏" : "♡ 收藏" }}</button>
          <button class="btn act-star" @click="cycleStars">★ {{ current.stars || 0 }}</button>
          <button class="btn act-tag" title="编辑标签" @click="editTags">✎ 标签</button>
        </div>
        <div class="act-row">
          <button class="btn act-ai" @click="runWd14(current)">🏷 WD14</button>
          <button class="btn act-album" title="加入相册" @click="addToAlbum">＋ 入册</button>
          <button class="btn act-similar" title="查找相似图片" @click="similar">≈ 相似</button>
        </div>
        <div class="act-row">
          <button class="btn act-reveal" title="在资源管理器中打开" @click="api.reveal(current.path)">▭ 路径</button>
          <button
            v-if="!current.is_video"
            class="btn act-raw"
            @click="rawMode = !rawMode; zoom = 1; toast(rawMode ? '已切换到原图' : '已切回预览图')"
          >⤓ {{ rawMode ? "预览图" : "原图" }}</button>
        </div>
        <div class="act-row">
          <button class="btn danger act-delete" @click="recycle">♻ 删除</button>
          <button class="btn act-tiktok" title="进入抖音模式" @click="openTiktok">▶ 抖音</button>
        </div>
      </div>
    </aside>
  </div>
</template>
