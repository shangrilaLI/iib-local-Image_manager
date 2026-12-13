<script setup>
import { computed, onMounted, ref } from "vue";
import { loadTags, navigate, state, toast, uiConfirm, uiForm, uiPrompt } from "../store";
import { t } from "../i18n";
import { api } from "../api";
import { ALBUM_COLORS } from "../utils";

const loading = ref(true);

const TYPE_LABEL = { custom: "自定义", size: "尺寸", "Media Type": "类型", ai: "AI 标签" };
const typeLabel = (type) => TYPE_LABEL[type] || type;

const groups = computed(() => {
  const map = {};
  state.tags.forEach((t) => {
    (map[t.type] = map[t.type] || []).push(t);
  });
  return map;
});

async function load() {
  loading.value = true;
  try {
    await loadTags();
  } finally {
    loading.value = false;
  }
}

async function newTag() {
  const name = await uiPrompt("新建标签", "", "名称", "先建好，编辑标签时可直接勾选");
  if (!name) return;
  await api.createTag({ name });
  await load();
}

async function preset() {
  const r = await api.presetTags();
  toast(`新增 ${r.created} 个常用标签`);
  await load();
}

async function editTag(t) {
  const form = await uiForm("编辑标签", [
    { key: "new_name", label: "名称", value: t.name, placeholder: "改成已有名字＝合并" },
    { key: "color", label: "颜色", type: "color", value: t.color || "#4c9aff", options: ALBUM_COLORS },
    { key: "icon", label: "图标", type: "icon", value: t.icon || "▢" },
  ]);
  if (!form) return;
  await api.updateTag(t.name, {
    new_name: form.new_name || t.name,
    color: form.color,
    icon: form.icon,
  });
  toast("已更新");
  await load();
}

async function delTag(t) {
  const used = Number(t.count) || 0;
  const detail = used
    ? `还有 ${used} 张图在用这个标签，删除后这些图会一并失去该标签。`
    : "该标签当前没有图片使用。";
  if (!(await uiConfirm("删除标签", detail, { danger: true }))) return;
  await api.deleteTag(t.name, used > 0);
  toast(`已删除标签「${t.name}」`);
  if (state.filters.tag === t.name) state.filters.tag = "";
  await load();
}

function filterByTag(name) {
  navigate({ view: "timeline", q: "", filters: { ...state.filters, tag: name } });
}

onMounted(load);
</script>

<template>
  <div>
    <div class="view-head">
      <h1>{{ t('title.tags', state.lang) }}</h1>
      <span class="meta">{{ state.tags.length }} 个 · 点 ✎ 可改名/合并/改色/换图标</span>
      <div class="acts">
        <button class="btn" @click="preset">添加常用标签</button>
        <button class="btn primary" @click="newTag">＋ 新建标签</button>
      </div>
    </div>

    <div v-if="loading" class="empty">加载中…</div>
    <div v-else-if="!state.tags.length" class="empty">还没有标签</div>

    <div v-for="(tags, type) in groups" :key="type" class="sect">
      <h3>{{ typeLabel(type) }}</h3>
      <div class="tagrow" style="padding-bottom: 12px">
        <span v-for="t in tags" :key="t.name" style="display: inline-flex; align-items: center; gap: 4px">
          <button
            class="btn"
            :style="{ borderColor: t.color, color: t.color }"
            @click="filterByTag(t.name)"
          >
            <span style="display: inline-block; width: 8px; height: 8px; border-radius: 50%; margin-right: 6px; background: t.color"></span>
            <span v-if="t.icon" :style="{ marginRight: '4px' }">{{ t.icon }}</span>{{ t.name }}
            <span style="color: var(--dim)">{{ t.count }}</span>
          </button>
          <button v-if="t.type === 'custom'" class="btn" title="编辑" @click="editTag(t)">✎</button>
          <button class="btn" title="删除标签" @click="delTag(t)">🗑</button>
        </span>
      </div>
    </div>
  </div>
</template>
