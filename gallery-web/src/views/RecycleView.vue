<script setup>
import { computed, onMounted, ref } from "vue";
import { openCtx, state, toast, uiConfirm } from "../store";
import { t } from "../i18n";
import { api, recycleThumb } from "../api";
import { basename, humanSize } from "../utils";

const items = ref([]);
const count = ref(0);
const size = ref(0);
const loading = ref(true);
const visibleItems = computed(() => {
  const q = (state.q || "").trim().toLowerCase();
  if (!q) return items.value;
  return items.value.filter((it) =>
    String(it.orig_path || "").toLowerCase().includes(q)
  );
});

async function load() {
  loading.value = true;
  try {
    const data = await api.recycle();
    items.value = data.items || [];
    count.value = data.count || 0;
    size.value = data.size || 0;
  } catch (err) {
    toast(err.message);
  } finally {
    loading.value = false;
  }
}

async function restore(it) {
  const r = await api.restore([it.id]);
  if (r.errors && r.errors.length) toast(r.errors[0].error || "恢复失败");
  else toast("已恢复（相册/标签/评分会一并还原）");
  await load();
  window.dispatchEvent(new CustomEvent("iib:data-changed"));
}

async function purge(it) {
  if (!(await uiConfirm("彻底删除", "不可恢复", { danger: true }))) return;
  await api.purge([it.id]);
  toast("已彻底删除");
  await load();
}

async function rebuild() {
  const r = await api.rebuildRecycle();
  toast(`补回 ${r.added} 条记录`);
  await load();
}

async function clearAll() {
  if (!(await uiConfirm("清空回收站", "彻底删除回收站里的所有文件？", { danger: true }))) return;
  const ids = items.value.map((x) => x.id);
  if (!ids.length) return;
  await api.purge(ids);
  toast("已清空");
  await load();
}

function rowMenu(it) {
  return [
    { label: "恢复", run: () => restore(it) },
    { label: "打开所在文件夹", run: () => api.reveal(it.orig_path) },
    {
      label: "复制路径",
      run: () => {
        navigator.clipboard?.writeText(it.orig_path);
        toast("路径已复制");
      },
    },
    "-",
    { label: "彻底删除", danger: true, run: () => purge(it) },
  ];
}

function onCtx(e, it) {
  e.stopPropagation();
  openCtx(e.clientX, e.clientY, rowMenu(it));
}

onMounted(load);
</script>

<template>
  <div>
    <div class="view-head">
      <h1>{{ t('title.recycle', state.lang) }}</h1>
      <span class="meta">{{ visibleItems.length }} / {{ count }} 个文件 · {{ humanSize(size) }}<template v-if="state.q"> · 搜索“{{ state.q }}”</template></span>
      <div class="acts">
        <button class="btn" @click="rebuild">重建记录</button>
        <button class="btn danger" @click="clearAll">清空回收站</button>
      </div>
    </div>

    <div v-if="loading" class="empty">加载中…</div>
    <div v-else-if="!visibleItems.length" class="empty">{{ state.q ? `没有匹配“${state.q}”的回收站记录` : "回收站是空的" }}</div>
    <div v-else>
      <div v-for="it in visibleItems" :key="it.id" class="row" @contextmenu.prevent="onCtx($event, it)">
        <img :src="recycleThumb(it.id)" alt="" @error="(e) => (e.target.style.visibility = 'hidden')" />
        <div>
          <div class="n">{{ basename(it.orig_path) }}</div>
          <div class="p">删除前位置：{{ it.orig_path }}</div>
        </div>
        <div class="sz">{{ humanSize(it.size) }}</div>
        <div class="dt">{{ (it.deleted_at || "").replace("T", " ") }}</div>
        <div style="display: flex; gap: 6px">
          <button class="btn" @click="restore(it)">恢复</button>
          <button class="btn danger" @click="purge(it)">彻底删除</button>
        </div>
      </div>
    </div>
  </div>
</template>

