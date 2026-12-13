<script setup>
import { computed, onMounted, ref } from "vue";
import { navigate, state, toast } from "../store";
import { t } from "../i18n";
import { api } from "../api";
import { humanSize } from "../utils";

const data = ref(null);
const loading = ref(true);

const maxCount = computed(() => {
  if (!data.value) return 1;
  const all = [
    ...(data.value.by_format || []),
    ...(data.value.by_camera || []),
    ...(data.value.by_root || []),
  ];
  return Math.max(1, ...all.map((x) => x.count));
});

const pad = (n) => String(n).padStart(2, "0");
const iso = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;

const heat = computed(() => {
  const raw = data.value?.heatmap || {};
  const map = Array.isArray(raw) ? Object.fromEntries(raw.map((d) => [d.day, d.count])) : { ...raw };
  const today = new Date();
  const start = new Date(today);
  start.setDate(start.getDate() - 364);
  start.setDate(start.getDate() - start.getDay());
  const cells = [];
  for (let w = 0; w < 53; w += 1) {
    for (let d = 0; d < 7; d += 1) {
      const date = new Date(start);
      date.setDate(start.getDate() + w * 7 + d);
      if (date > today) {
        cells.push(null);
        continue;
      }
      const key = iso(date);
      cells.push({ day: key, count: map[key] || 0 });
    }
  }
  return cells;
});

const heatTotal = computed(() => heat.value.reduce((sum, c) => sum + (c ? c.count : 0), 0));

function pct(count) {
  return `${Math.max(2, Math.round((count / maxCount.value) * 100))}%`;
}

async function load() {
  loading.value = true;
  try {
    data.value = await api.stats();
  } catch (err) {
    toast(err.message);
  } finally {
    loading.value = false;
  }
}

onMounted(load);
</script>

<template>
  <div>
    <div class="view-head">
      <h1>{{ t("title.stats", state.lang) }}</h1>
      <span class="meta" v-if="data">{{ data.total }} 张 · {{ humanSize(data.size) }}</span>
      <div class="acts"><button class="btn" @click="load">刷新</button></div>
    </div>

    <div v-if="loading" class="empty">加载中…</div>
    <template v-else-if="data">
      <div class="stat-grid">
        <div class="stat-card">
          <div class="k">图片总数</div>
          <div class="v">{{ data.total }}</div>
          <div class="s">{{ humanSize(data.size) }}</div>
        </div>
        <div class="stat-card">
          <div class="k">收藏</div>
          <div class="v">{{ data.favorites || 0 }}</div>
          <div class="s">相册 {{ data.albums || 0 }} 个</div>
        </div>
        <div class="stat-card">
          <div class="k">重复图</div>
          <div class="v">{{ data.duplicate_groups || 0 }}</div>
          <div class="s">组</div>
        </div>
        <div class="stat-card">
          <div class="k">回收站</div>
          <div class="v">{{ humanSize(data.recycle_size || 0) }}</div>
          <div class="s">{{ data.recycle_count || 0 }} 个文件</div>
        </div>
      </div>

      <div class="sect">
        <h3>按格式</h3>
        <div
          v-for="f in data.by_format || []"
          :key="f.name"
          class="bar-row"
          style="cursor: pointer"
          @click="navigate({ view: 'timeline', q: '', filters: { ...state.filters, format: f.name } })"
        >
          <span>{{ f.name }}</span>
          <span class="track"><i :style="{ width: pct(f.count) }"></i></span>
          <span style="text-align: right">{{ f.count }}</span>
        </div>
      </div>

      <div class="sect">
        <h3>按设备</h3>
        <div
          v-for="c in data.by_camera || []"
          :key="c.name"
          class="bar-row"
          style="cursor: pointer"
          @click="navigate({ view: 'timeline', q: '', filters: { ...state.filters, camera: c.name } })"
        >
          <span>{{ c.name }}</span>
          <span class="track"><i :style="{ width: pct(c.count) }"></i></span>
          <span style="text-align: right">{{ c.count }}</span>
        </div>
      </div>

      <div class="sect">
        <h3>按来源</h3>
        <div
          v-for="r in data.by_root || []"
          :key="r.path"
          class="bar-row"
          style="cursor: pointer"
          @click="navigate({ view: 'timeline', q: '', filters: { ...state.filters, root: r.path } })"
        >
          <span>{{ r.name }}</span>
          <span class="track"><i :style="{ width: pct(r.count) }"></i></span>
          <span style="text-align: right">{{ r.count }}</span>
        </div>
      </div>

      <div class="sect">
        <h3>拍摄热力图（近一年）<span style="color: var(--dim); font-size: 12px; font-weight: 400; margin-left: 8px">{{ heatTotal }} 张在近 365 天内拍摄</span></h3>
        <div class="heatmap">
          <i
            v-for="(c, i) in heat"
            :key="i"
            :title="c ? `${c.day} · ${c.count} 张` : ''"
            :style="{ background: c && c.count ? `rgba(208,63,10,${Math.min(0.9, 0.25 + c.count / 12)})` : (c ? '#1b2129' : 'transparent') }"
          ></i>
        </div>
      </div>
    </template>
  </div>
</template>
