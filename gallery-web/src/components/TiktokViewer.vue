<script setup>
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from "vue";
import {
  loadAlbums,
  loadTags,
  state,
  toast,
  uiChoose,
  uiConfirm,
  uiTagPicker,
} from "../store";
import { api, fileUrl, thumbUrl } from "../api";
import { humanSize } from "../utils";

const scroller = ref(null);
const index = ref(state.immersive.index || 0);
const fitMode = ref("contain");
const muted = ref(true);
const uiVisible = ref(true);
const showInfo = ref(false);
const videoEl = ref(null);

const items = computed(() => state.immersive.items);
const open = computed(() => state.immersive.open && items.value.length > 0);
const current = computed(() => items.value[index.value] || null);
const tagMeta = computed(() => Object.fromEntries((state.tags || []).map((t) => [t.name, t])));

function scrollerHeight() {
  return scroller.value ? scroller.value.clientHeight : window.innerHeight;
}

function scrollToIndex(i, smooth = false) {
  const el = scroller.value;
  if (!el) return;
  el.scrollTo({ top: i * scrollerHeight(), behavior: smooth ? "smooth" : "auto" });
}

function close() {
  state.immersive.open = false;
}

function openDetail() {
  state.detail = {
    open: true,
    items: state.immersive.items,
    index: index.value,
  };
  state.immersive.open = false;
}

function go(delta) {
  const next = Math.min(Math.max(0, index.value + delta), items.value.length - 1);
  if (next === index.value) return;
  index.value = next;
  state.immersive.index = next;
  scrollToIndex(next, true);
}

let scrollTimer = null;
function onScroll() {
  const el = scroller.value;
  if (!el) return;
  clearTimeout(scrollTimer);
  scrollTimer = setTimeout(() => {
    const i = Math.round(el.scrollTop / scrollerHeight());
    if (i !== index.value && i >= 0 && i < items.value.length) {
      index.value = i;
      state.immersive.index = i;
    }
  }, 90);
}

watch(
  () => state.immersive.index,
  (v) => {
    if (typeof v !== "number" || v === index.value) return;
    index.value = Math.min(Math.max(0, v), Math.max(0, items.value.length - 1));
    scrollToIndex(index.value);
  }
);

watch(
  () => state.immersive.open,
  async (v) => {
    if (!v) return;
    showInfo.value = false;
    uiVisible.value = true;
    index.value = Math.min(Math.max(0, state.immersive.index || 0), Math.max(0, items.value.length - 1));
    await nextTick();
    scrollToIndex(index.value);
  }
);

watch(index, (v) => {
  state.immersive.index = v;
});

function toggleUi() {
  showInfo.value = false;
  uiVisible.value = !uiVisible.value;
}

function togglePlay() {
  const el = Array.isArray(videoEl.value) ? videoEl.value[0] : videoEl.value;
  if (!el) return;
  if (el.paused) el.play().catch(() => {});
  else el.pause();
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
  try {
    const fresh = await api.photo(p.id);
    Object.assign(p, fresh);
  } catch (err) {
    /* ignore */
  }
}

async function addToAlbum() {
  const p = current.value;
  if (!p) return;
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
}

async function similar() {
  const p = current.value;
  if (!p) return;
  const data = await api.similar(p.id, Number(state.settings.similarThreshold) || 8, 60);
  if (!data.items || !data.items.length) return toast("没有相似图片");
  showInfo.value = false;
  state.immersive.items = data.items;
  state.immersive.index = 0;
  index.value = 0;
  await nextTick();
  scrollToIndex(0);
}

async function recycle() {
  const p = current.value;
  if (!p) return;
  if (!(await uiConfirm("移到回收站", "可以在回收站恢复", { danger: true }))) return;
  await api.recyclePhotos({ ids: [p.id] });
  toast("已移入回收站");
  await loadAlbums();
  window.dispatchEvent(new CustomEvent("iib:data-changed"));
  items.value.splice(index.value, 1);
  if (!items.value.length) return close();
  index.value = Math.min(index.value, items.value.length - 1);
  await nextTick();
  scrollToIndex(index.value);
}

function copyPath() {
  const p = current.value;
  if (!p) return;
  navigator.clipboard?.writeText(p.path);
  toast("路径已复制");
}

function onKey(e) {
  if (!open.value) return;
  if (e.defaultPrevented) return;
  if (state.dialog) return;
  if (e.key === "Escape") {
    if (showInfo.value) showInfo.value = false;
    else close();
    return;
  }
  const tag = e.target && e.target.tagName;
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
  if (showInfo.value) return;
  if (["ArrowDown", "PageDown", " "].includes(e.key)) {
    e.preventDefault();
    go(1);
  } else if (["ArrowUp", "PageUp"].includes(e.key)) {
    e.preventDefault();
    go(-1);
  }
}

function onResize() {
  scrollToIndex(index.value);
}

onMounted(() => {
  document.addEventListener("keydown", onKey);
  window.addEventListener("resize", onResize);
});
onUnmounted(() => {
  document.removeEventListener("keydown", onKey);
  window.removeEventListener("resize", onResize);
  clearTimeout(scrollTimer);
});
</script>

<template>
  <div v-if="open" class="tk">
    <div ref="scroller" class="tk-scroll" @scroll.passive="onScroll">
      <section v-for="(p, i) in items" :key="p.id" class="tk-slide">
        <video
          v-if="p.is_video && i === index"
          ref="videoEl"
          class="tk-media"
          :src="fileUrl(p.id)"
          :style="{ objectFit: fitMode }"
          :muted="muted"
          autoplay
          loop
          playsinline
          @click="togglePlay"
        ></video>
        <img
          v-else-if="Math.abs(i - index) <= 2"
          class="tk-media"
          :src="i === index ? fileUrl(p.id) : thumbUrl(p.id, 512)"
          :alt="p.name"
          :style="{ objectFit: fitMode }"
          @click="toggleUi"
        />
        <img v-else class="tk-media tk-dim" :src="thumbUrl(p.id, 64)" alt="" />
      </section>
    </div>

    <div class="tk-rail" :class="{ hidden: !uiVisible }">
      <button title="关闭 Esc" @click.stop="close">✕</button>
      <button title="铺满 / 完整显示" @click.stop="fitMode = fitMode === 'contain' ? 'cover' : 'contain'">⤢</button>
      <button v-if="current && current.is_video" title="声音" @click.stop="muted = !muted">
        {{ muted ? "🔇" : "🔊" }}
      </button>
      <button title="收藏" :class="{ on: current && current.favorite }" @click.stop="toggleFav">♥</button>
      <button title="编辑标签" @click.stop="editTags">🏷</button>
      <button title="加入相册" @click.stop="addToAlbum">＋</button>
      <button title="找相似" @click.stop="similar">≈</button>
      <button title="详情" @click.stop="showInfo = !showInfo">i</button>
    </div>

    <div class="tk-bottom" :class="{ hidden: !uiVisible }">
      <div class="tk-name">{{ current ? current.name : "" }}</div>
      <div class="tk-progress"><i :style="{ width: `${((index + 1) / items.length) * 100}%` }"></i></div>
      <div class="tk-count">{{ index + 1 }} / {{ items.length }}</div>
    </div>

    <div class="tk-nav left" :class="{ off: index === 0 }" @click.stop="go(-1)">‹</div>
    <div class="tk-nav right" :class="{ off: index >= items.length - 1 }" @click.stop="go(1)">›</div>

    <div v-if="showInfo && current" class="tk-sheet-mask" @click.self="showInfo = false">
      <div class="tk-sheet">
        <div class="tk-sheet-head">
          <span>详情</span>
          <button @click.stop="showInfo = false">✕</button>
        </div>
        <div class="tk-sheet-actions">
          <button class="btn danger" @click.stop="recycle">♻ 删除</button>
          <button class="btn" @click.stop="addToAlbum">＋ 入册</button>
          <button class="btn" @click.stop="editTags">标签</button>
          <button class="btn" @click.stop="similar">≈ 相似</button>
          <button class="btn" @click.stop="openDetail">☰ 详情页</button>
          <button class="btn" @click.stop="copyPath">⧉ 复制路径</button>
          <button class="btn" @click.stop="api.reveal(current.path)">▭ 打开路径</button>
          <a class="btn" :href="fileUrl(current.id)" target="_blank" rel="noreferrer">⤓ 原图</a>
        </div>
        <dl class="tk-kv">
          <dt>拍摄</dt><dd>{{ (current.taken_at || current.date || "").replace("T", " ") || "—" }}</dd>
          <dt>设备</dt><dd>{{ current.camera || "—" }}</dd>
          <dt>尺寸</dt><dd>{{ current.width || "—" }} × {{ current.height || "—" }}</dd>
          <dt>格式</dt><dd>{{ current.format || "—" }}</dd>
          <dt>大小</dt><dd>{{ humanSize(current.size) }}</dd>
          <dt>路径</dt><dd class="path">{{ current.path }}</dd>
        </dl>
        <div class="tk-tags">
          <span class="lbl">标签</span>
          <button
            v-for="t in current.tags || []"
            :key="t"
            class="tag"
            :style="{ borderColor: (tagMeta[t] || {}).color || '' }"
            @click.stop="editTags"
          >
            <i v-if="(tagMeta[t] || {}).icon" :style="{ fontStyle: 'normal', color: (tagMeta[t] || {}).color || 'inherit' }">{{ (tagMeta[t] || {}).icon }}</i>
            {{ t }}
          </button>
          <button v-if="!(current.tags || []).length" class="tag" style="opacity: 0.7" @click.stop="editTags">无标签，点此添加</button>
        </div>
      </div>
    </div>
  </div>
</template>
