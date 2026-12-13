<script setup>
import { computed, onMounted, ref, watch } from "vue";
import PhotoCard from "../components/PhotoCard.vue";
import { makePhotoActions } from "../composables/photoActions";
import { state, toast, uiConfirm } from "../store";
import { t } from "../i18n";
import { api } from "../api";
import { humanSize } from "../utils";

const kind = ref(state.dupKind || "pixel");
const groups = ref([]);
const savedThreshold = Number(localStorage.getItem("iib.similar.threshold"));
const threshold = ref(
  Number.isFinite(savedThreshold) && savedThreshold > 0
    ? savedThreshold
    : state.similarThreshold || 8
);
const loading = ref(false);
const uploadResults = ref([]);
const mains = ref({});
const uploadState = ref("");
const fileInput = ref(null);
const visibleGroups = computed(() => {
  const q = (state.q || "").trim().toLowerCase();
  if (!q) return groups.value;
  return groups.value
    .map((g, gi) => ({
      ...g,
      _gi: gi,
      items: (g.items || []).filter((p) =>
        String(p.name || p.path || "").toLowerCase().includes(q)
      ),
    }))
    .filter((g) => g.items.length);
});

const visiblePhotos = computed(() =>
  kind.value === "upload"
    ? uploadResults.value
    : visibleGroups.value.flatMap((g) => g.items || [])
);

const actions = makePhotoActions(() => visiblePhotos.value, async () => {});

watch(
  visiblePhotos,
  (list) => {
    if (state.view === "dupes") state.photos = list;
  },
  { immediate: true }
);

async function load() {
  loading.value = true;
  try {
    if (kind.value === "pixel") {
      await api.computeDuplicates(300).catch(() => {});
      const data = await api.duplicates();
      groups.value = data.groups || [];
    } else if (kind.value === "similar") {
      const data = await api.similarGroups(threshold.value, 2);
      groups.value = data.groups || [];
    } else {
      groups.value = [];
    }
  } catch (err) {
    toast(err.message);
  } finally {
    loading.value = false;
  }
}

function mainId(gi, g) {
  return mains.value[gi] || (g.items[0] || {}).id;
}

function setMain(gi, id) {
  mains.value = { ...mains.value, [gi]: id };
}

async function keepFirst(g, gi) {
  const keep = mainId(gi, g);
  const ids = g.items.filter((p) => p.id !== keep).map((p) => p.id);
  if (!ids.length) return;
  if (!(await uiConfirm("移到回收站", `把 ${ids.length} 张移入回收站？`, { danger: true }))) return;
  await api.recyclePhotos({ ids });
  toast(`已移入回收站 ${ids.length} 张`);
  await load();
}

async function upload(event) {
  const file = event.target.files?.[0];
  if (!file) return;
  uploadState.value = "正在检索…";
  uploadResults.value = [];
  try {
    const r = await api.uploadSimilar(file, threshold.value);
    uploadState.value = `找到 ${r.count} 张（阈值 ${r.threshold}）`;
    uploadResults.value = r.items || [];
  } catch (err) {
    uploadState.value = "";
    toast(err.message);
  }
}

watch(kind, load);
watch(threshold, (value) => {
  state.similarThreshold = value;
  localStorage.setItem("iib.similar.threshold", String(value));
  if (kind.value === "similar") load();
});

onMounted(load);
</script>

<template>
  <div>
    <div class="view-head">
      <h1>{{ t('title.dupes', state.lang) }}</h1>
      <span class="meta">{{ kind === 'upload' ? '' : `${visibleGroups.length} 组` }}<template v-if="state.q"> · 搜索“{{ state.q }}”</template></span>
      <div class="acts">
        <div class="seg">
          <button :class="{ on: kind === 'pixel' }" @click="kind = 'pixel'">像素重复</button>
          <button :class="{ on: kind === 'similar' }" @click="kind = 'similar'">相似图</button>
          <button :class="{ on: kind === 'upload' }" @click="kind = 'upload'">以图搜图</button>
        </div>
        <span v-if="kind === 'similar'" class="chip">阈值
          <input type="range" min="0" max="20" v-model.number="threshold" style="width: 110px; accent-color: #d03f0a" />
          <b style="color: #ffb08a">{{ threshold }}</b>
        </span>
        <button class="btn" @click="load">重新计算</button>
      </div>
    </div>

    <div v-if="kind === 'upload'" class="sect" style="padding: 16px">
      <div class="desc">上传一张图片，在库里找相似的（pHash 汉明距离 ≤ 阈值）。不会写入库。</div>
      <div style="display: flex; gap: 10px; align-items: center; flex-wrap: wrap">
        <input ref="fileInput" type="file" accept="image/*" style="display: none" @change="upload" />
        <button class="btn primary" @click="fileInput.click()">选择图片…</button>
        <span class="chip">阈值
          <input type="range" min="0" max="20" v-model.number="threshold" style="width: 110px; accent-color: #d03f0a" />
          <b style="color: #ffb08a">{{ threshold }}</b>
        </span>
        <span class="meta">{{ uploadState }}</span>
      </div>
      <div v-if="uploadResults.length" class="grid" style="margin-top: 12px">
        <PhotoCard
          v-for="p in uploadResults"
          :key="p.id"
          :photo="p"
          @open="actions.openPhoto"
          @dups="actions.showDups"
          @favorite="actions.favorite"
          @stars="actions.setStars"
          @ctx="actions.onCtx"
        />
      </div>
      <div v-else-if="uploadState && !loading" class="empty">没找到相似图片，可以调高阈值再试</div>
    </div>

    <div v-if="loading" class="empty">加载中…</div>
    <template v-else-if="kind !== 'upload'">
      <div v-for="(g, gi) in visibleGroups" :key="g.id || g.hash" class="sect">
        <h3>{{ g.count }} 张{{ kind === 'pixel' ? '相同' : '相似' }} · {{ humanSize(g.size || 0) }}</h3>
        <div class="grid" style="grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); padding-bottom: 8px">
          <div v-for="p in g.items" :key="p.id" class="main-wrap">
            <PhotoCard
              :photo="p"
              :size="256"
              @open="actions.openPhoto"
              @dups="actions.showDups"
              @favorite="actions.favorite"
              @stars="actions.setStars"
              @ctx="actions.onCtx"
            />
            <button
              class="main-pick"
              :class="{ on: mainId(g._gi ?? gi, g) === p.id }"
              @click.stop="setMain(g._gi ?? gi, p.id)"
            >{{ mainId(g._gi ?? gi, g) === p.id ? "✓ 主图" : "设为主图" }}</button>
          </div>
        </div>
        <button class="btn danger" @click="keepFirst(g, g._gi ?? gi)">保留主图，其余移到回收站</button>
      </div>
      <div v-if="!visibleGroups.length" class="empty">{{ state.q ? `没有匹配“${state.q}”的重复图` : "没有找到" }}</div>
    </template>
  </div>
</template>
