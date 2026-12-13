<script setup>
import { reactive, ref, watch } from "vue";
import { loadAlbums, state, toast } from "../store";
import { api } from "../api";

const form = reactive({
  name: "",
  root: "",
  camera: "",
  format: "",
  tag: "",
  stars: 0,
  hue: "",
  from: "",
  to: "",
});
const preview = ref("");
const saving = ref(false);

function reset() {
  const album = state.ruleEditor.album;
  form.name = album ? album.name : "";
  const rule = (album && album.rule) || {};
  form.root = (rule.root_ids || [""])[0] || "";
  form.camera = (rule.camera || [""])[0] || "";
  form.format = (rule.formats || [""])[0] || "";
  form.tag = (rule.tags || [""])[0] || "";
  form.stars = (rule.rating || {}).min_stars || 0;
  form.hue = (rule.hue || [""])[0] ?? "";
  form.from = (rule.date || {}).from || "";
  form.to = (rule.date || {}).to || "";
  preview.value = "";
}

watch(
  () => state.ruleEditor,
  (v) => {
    if (v.open) reset();
  },
  { deep: true }
);

function collect() {
  const rule = {};
  if (form.root) rule.root_ids = [form.root];
  if (form.camera) rule.camera = [form.camera];
  if (form.format) rule.formats = [form.format];
  if (form.tag) rule.tags = [form.tag];
  if (form.stars) rule.rating = { min_stars: Number(form.stars) };
  if (form.hue !== "") rule.hue = [Number(form.hue)];
  if (form.from || form.to) rule.date = { from: form.from || null, to: form.to || null };
  return rule;
}

async function previewCount() {
  const rule = collect();
  if (!Object.keys(rule).length) return (preview.value = "还没有条件");
  try {
    const r = await api.rulePreview(rule);
    preview.value = `命中 ${r.count} 张${r.capped ? "（上限 500）" : ""}`;
  } catch (err) {
    preview.value = err.message;
  }
}

async function save() {
  if (!form.name.trim()) return toast("先给相册起个名字");
  const rule = collect();
  if (!Object.keys(rule).length) return toast("至少设置一个条件");
  saving.value = true;
  try {
    const album = state.ruleEditor.album;
    if (album) await api.updateAlbum(album.id, { name: form.name, rule });
    else await api.createAlbum({ name: form.name, kind: "smart", rule });
    await loadAlbums();
    toast("已保存智能相册");
    state.ruleEditor = { open: false, album: null };
  } catch (err) {
    toast(err.message);
  } finally {
    saving.value = false;
  }
}

function close() {
  state.ruleEditor = { open: false, album: null };
}
</script>

<template>
  <div v-if="state.ruleEditor.open" class="modal on">
    <div class="modal-card">
      <h3>{{ state.ruleEditor.album ? `编辑规则 · ${state.ruleEditor.album.name}` : "新建智能相册" }}</h3>
      <label>名称 <input v-model="form.name" placeholder="例如：最近 30 天横图" /></label>
      <label>目录
        <select v-model="form.root">
          <option value="">不限</option>
          <option v-for="r in state.roots.filter((x) => !x.disabled)" :key="r.path" :value="r.path">{{ r.name }}</option>
        </select>
      </label>
      <label>相机
        <select v-model="form.camera">
          <option value="">不限</option>
          <option v-for="c in state.cameras" :key="c" :value="c">{{ c }}</option>
        </select>
      </label>
      <label>格式
        <select v-model="form.format">
          <option value="">不限</option>
          <option v-for="f in ['JPEG', 'PNG', 'HEIC', 'TIFF', 'WEBP', 'AVIF', 'GIF', 'BMP', 'JXL', 'RAW', 'MP4', 'MOV', 'WEBM']" :key="f" :value="f">{{ f }}</option>
        </select>
      </label>
      <label>标签
        <select v-model="form.tag">
          <option value="">不限</option>
          <option v-for="t in state.tags.filter((x) => x.type === 'custom')" :key="t.name" :value="t.name">{{ t.name }}</option>
        </select>
      </label>
      <label>星级
        <select v-model.number="form.stars">
          <option :value="0">不限</option>
          <option :value="3">≥3 星</option>
          <option :value="4">≥4 星</option>
          <option :value="5">5 星</option>
        </select>
      </label>
      <label>色系
        <select v-model="form.hue">
          <option value="">不限</option>
          <option v-for="(n, i) in ['红','橙','黄','绿','青','蓝','紫','粉','棕','黑','白','灰']" :key="n" :value="String(i)">{{ n }}</option>
        </select>
      </label>
      <label>日期
        <span style="display: flex; gap: 6px">
          <input type="date" v-model="form.from" />
          <input type="date" v-model="form.to" />
        </span>
      </label>
      <div style="font-size: 12.5px; color: var(--dim); min-height: 18px">{{ preview }}</div>
      <div class="modal-actions">
        <button class="btn" @click="previewCount">预览命中</button>
        <button class="btn" @click="close">取消</button>
        <button class="btn primary" :disabled="saving" @click="save">保存</button>
      </div>
    </div>
  </div>
</template>
