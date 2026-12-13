<script setup>
import { onMounted, onUnmounted, ref, watch } from "vue";
import { loadTags, patchPhotoTags, state, toast } from "../store";
import { api } from "../api";

const selected = ref([]);
const busy = ref(false);

watch(
  () => state.wd14.open,
  (open) => {
    if (!open) return;
    selected.value = (state.wd14.items || []).map((i) => i.name);
    busy.value = false;
  }
);

watch(
  () => state.wd14.items,
  (items) => {
    if (!state.wd14.open) return;
    selected.value = (items || []).map((i) => i.name);
  }
);

function close() {
  state.wd14.open = false;
}

function toggle(name) {
  if (selected.value.includes(name)) selected.value = selected.value.filter((n) => n !== name);
  else selected.value = [...selected.value, name];
}

function selectAll(on) {
  selected.value = on ? (state.wd14.items || []).map((i) => i.name) : [];
}

async function apply() {
  if (busy.value) return;
  if (!selected.value.length) return close();
  busy.value = true;
  try {
    let r;
    let appliedItems = [];
    if (state.wd14.mode === "batch") {
      appliedItems = Object.entries(state.wd14.perImage || {})
        .map(([imageId, tags]) => ({
          image_id: Number(imageId),
          tags: (tags || []).filter((n) => selected.value.includes(n)),
        }))
        .filter((it) => it.tags.length);
      r = await api.wd14ApplyBatch(appliedItems);
    } else {
      r = await api.wd14Apply(state.wd14.imageId, selected.value);
    }
    if (!r.added) toast("没有新增：所选标签都已存在");
    else toast(`已添加 ${r.added} 个标签`);
    if (state.wd14.mode === "batch") {
      for (const item of appliedItems) patchPhotoTags([item.image_id], item.tags, []);
    } else {
      patchPhotoTags([state.wd14.imageId], selected.value, []);
    }
    await loadTags();
    close();
  } catch (err) {
    toast(err.message || "WD14 应用失败");
  } finally {
    busy.value = false;
  }
}

function onKey(e) {
  if (e.key === "Escape" && state.wd14.open) close();
}

onMounted(() => document.addEventListener("keydown", onKey));
onUnmounted(() => document.removeEventListener("keydown", onKey));
</script>

<template>
  <div v-if="state.wd14.open" class="dlg-mask on" @click.self="close">
    <div class="dlg wd14-dlg">
      <h3 style="margin: 0 0 4px">{{ state.wd14.mode === "batch" ? "WD14 共同标签" : "WD14 反推" }}</h3>
      <div class="wd14-sub">
        {{ state.wd14.title }} ·
        {{ state.wd14.mode === "batch" ? "只显示至少 2 张共有的标签，勾选后按图片分别添加" : "勾选要添加的标签" }}
      </div>

      <div class="wd14-tools">
        <button class="btn" @click="selectAll(true)">全选</button>
        <button class="btn" @click="selectAll(false)">全不选</button>
        <span class="wd14-count">已选 {{ selected.length }} / {{ (state.wd14.items || []).length }}</span>
      </div>

      <div v-if="!(state.wd14.items || []).length" class="empty" style="padding: 24px 0">没有识别到标签</div>
      <div v-else class="wd14-list">
        <div v-for="it in state.wd14.items" :key="it.name" class="wd14-row" @click="toggle(it.name)">
          <input type="checkbox" :checked="selected.includes(it.name)" @change="toggle(it.name)" @click.stop />
          <span class="wd14-name">{{ it.name }}</span>
          <span class="wd14-score">
            {{ state.wd14.mode === "batch" ? `${it.count}/${state.wd14.total} 张` : `${Math.round(it.score * 100)}%` }}
          </span>
        </div>
      </div>

      <div class="actions">
        <button class="btn" @click="close">取消</button>
        <button class="btn primary" :disabled="busy" @click="apply">
          {{ busy ? "应用中…" : `应用 (${selected.length})` }}
        </button>
      </div>
    </div>
  </div>
</template>
