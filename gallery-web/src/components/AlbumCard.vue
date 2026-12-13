<script setup>
import { highlight } from "../utils";

const props = defineProps({
  album: { type: Object, required: true },
  q: { type: String, default: "" },
});
const emit = defineEmits(["open", "ctx"]);
</script>

<template>
  <div
    class="album-card"
    :class="{ 'smart-card': album.kind === 'smart' }"
    @click="$emit('open', album)"
    @contextmenu.prevent="$emit('ctx', $event, album)"
  >
    <img v-if="album.cover" :src="album.cover" :alt="album.name" />
    <div v-else class="ph">▦</div>
    <div class="ac-veil"></div>
    <span v-if="album.kind === 'smart'" class="badge">◇ 智能</span>
    <div class="ac-info">
      <b><span :style="{ color: album.color || 'inherit' }">{{ album.icon || "▢" }}</span> <span v-html="highlight(album.name, q)"></span></b>
      <span>{{ album.count }} 张<template v-if="album.subs"> · {{ album.subs }} 个子相册</template></span>
    </div>
  </div>
</template>
