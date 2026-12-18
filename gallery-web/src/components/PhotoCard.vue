<script setup>
import { computed } from "vue";
import { state, toggleSelect } from "../store";
import { fmtDuration, humanSize } from "../utils";
import { fileUrl, thumbUrl } from "../api";

const props = defineProps({
  photo: { type: Object, required: true },
  size: { type: Number, default: 256 },
});
const emit = defineEmits(["open", "ctx", "favorite", "stars", "dups"]);

const selected = computed(() => state.selection.has(props.photo.id));
const day = computed(() => (props.photo.taken_at || props.photo.date || "").slice(5, 10));
const taken = computed(() => (props.photo.taken_at || props.photo.date || "").replace("T", " "));
const isDupes = computed(() => state.view === "dupes");
const isGrid = computed(() => isDupes.value || state.layout === "grid");
const isMasonry = computed(() => !isDupes.value && state.layout === "masonry");
const styleKey = computed(() => {
  const ctx = isDupes.value ? "dupes" : state.view === "folders" ? "folder" : "album";
  const layout = isDupes.value || state.layout === "grid" ? "grid" : "timeline";
  return ctx + layout.charAt(0).toUpperCase() + layout.slice(1);
});
const cfg = computed(() => ((state.settings.cardStyle || {})[styleKey.value]) || {});
const showInfo = computed(() => !isMasonry.value && !!cfg.value.info);
const fillMode = computed(() => (cfg.value.fill === "cover" ? "cover" : "contain"));
const thumbStyle = computed(() => {
  const rule = cfg.value.bg || "theme";
  const bg = { theme: "var(--bg)", black: "#000", white: "#fff", card: "var(--panel)" }[rule] || "var(--bg)";
  return { borderColor: cfg.value.border || "", background: bg };
});

function onCardClick(e) {
  if (e.ctrlKey || e.metaKey || e.shiftKey) {
    toggleSelect(props.photo.id);
    return;
  }
  emit("open", props.photo);
}
function onCheck(e) {
  e.stopPropagation();
  toggleSelect(props.photo.id);
}
function onFav(e) {
  e.stopPropagation();
  emit("favorite", props.photo);
}
function onStar(e, n) {
  e.stopPropagation();
  emit("stars", props.photo, n);
}
function onContext(e) {
  e.preventDefault();
  e.stopPropagation();
  emit("ctx", e, props.photo);
}
function onMore(e) {
  e.stopPropagation();
  const rect = e.currentTarget.getBoundingClientRect();
  emit("ctx", { clientX: rect.left - 140, clientY: rect.bottom + 4 }, props.photo);
}
function onDragStart(e) {
  const ids = state.selection.has(props.photo.id) ? [...state.selection] : [props.photo.id];
  e.dataTransfer.setData("text/iib-photos", JSON.stringify(ids));
  e.dataTransfer.effectAllowed = "copy";
}
function onImgError(e) {
  const img = e.target;
  if (img.dataset.fallback) return;
  if (!img.dataset.retrySmall && props.size > 256) {
    img.dataset.retrySmall = "1";
    img.src = thumbUrl(props.photo.id, 256);
    return;
  }
  if (!img.dataset.retryFull) {
    img.dataset.retryFull = "1";
    img.src = fileUrl(props.photo.id);
    return;
  }
  img.dataset.fallback = "1";
  const label = props.photo.format || "无法预览";
  const svg =
    `<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256">` +
    `<rect width="100%" height="100%" fill="#1a1e26"/>` +
    `<text x="50%" y="47%" fill="#6a7484" font-size="14" text-anchor="middle" font-family="sans-serif">${label}</text>` +
    `<text x="50%" y="56%" fill="#4b5563" font-size="12" text-anchor="middle" font-family="sans-serif">无法解码</text>` +
    `</svg>`;
  e.target.src = "data:image/svg+xml;utf8," + encodeURIComponent(svg);
}
</script>

<template>
  <div :class="showInfo ? 'cell' : ''">
    <div
      class="card"
      :class="{ sel: selected, selecting: state.selection.size > 0, 'view-album': state.view === 'album', 'view-folders': state.view === 'folders', 'grid-card': isGrid, 'masonry-card': isMasonry, 'contain-card': !isMasonry }"
      draggable="true"
      @click="onCardClick"
      @contextmenu="onContext"
      @dragstart="onDragStart"
    >
      <div class="thumb" :style="isMasonry ? {} : thumbStyle">
        <img
          :key="`${photo.id}-${size}`"
          :src="thumbUrl(photo.id, size)"
          :alt="photo.name"
          loading="lazy"
          :style="isMasonry ? {} : { objectFit: fillMode }"
          @error="onImgError"
        />
        <span v-if="photo.dup" class="dup" @click.stop="$emit('dups', photo)">×{{ photo.dup }}</span>
        <span v-if="photo.is_video" class="dup" style="left: 8px; top: auto; bottom: 8px">
          ▶ {{ fmtDuration(photo.duration) }}
        </span>
        <span class="fav" :class="{ on: photo.favorite }" @click="onFav">
          {{ photo.favorite ? "♥" : "♡" }}
        </span>
        <div class="stars" :class="{ always: photo.stars }">
          <i v-for="n in 5" :key="n" :class="{ on: n <= (photo.stars || 0) }" @click="onStar($event, n)">★</i>
        </div>
        <button class="more" title="更多操作" @click="onMore">⋯</button>
        <div class="veil"></div>
        <span class="hover-date">{{ day }}</span>
        <div class="check" @click="onCheck">✓</div>
      </div>

      <div v-if="showInfo" class="grid-info">
        <b :title="photo.name">{{ photo.name }}</b>
        <div class="gi-row">
          <span>file {{ humanSize(photo.size) }}</span>
          <span>{{ taken }}</span>
        </div>
      </div>
    </div>

  </div>
</template>
