<script setup>
import { computed, nextTick, ref, watch } from "vue";
import { closeDialog, state } from "../store";
import { ICON_CHOICES } from "../utils";

const dialog = computed(() => state.dialog);
const bodyRef = ref(null);
const values = ref({});
const promptValue = ref("");
const chosenTags = ref([]);
const tagFilter = ref("");
const showSystem = ref(false);
const removedSystem = ref([]);

watch(
  () => state.dialog,
  async (dlg) => {
    if (!dlg) return;
    promptValue.value = dlg.value || "";
    chosenTags.value = [...(dlg.selected || [])];
    removedSystem.value = [];
    showSystem.value = false;
      tagFilter.value = "";
    const init = {};
    (dlg.fields || []).forEach((f) => {
      init[f.key] = f.value ?? "";
    });
    values.value = init;
    await nextTick();
    const input = bodyRef.value?.querySelector("input:not([type=hidden]), textarea");
    input?.focus();
    input?.select?.();
  }
);

function ok() {
  const dlg = dialog.value;
  if (!dlg) return;
  if (dlg.kind === "prompt") return closeDialog(promptValue.value.trim());
  if (dlg.kind === "confirm") return closeDialog(true);
  if (dlg.kind === "choose") return closeDialog(null);
  if (dlg.kind === "tags") return closeDialog({ names: [...chosenTags.value], removed: [...removedSystem.value] });
  if (dlg.kind === "alert") return closeDialog(true);
  if (dlg.kind === "form") return closeDialog({ ...values.value });
}

function cancel() {
  const dlg = dialog.value;
  closeDialog(dlg && dlg.kind === "choose" ? null : null);
}

function chooseItem(item) {
  closeDialog(item);
}

function toggleSystem(name) {
  if (removedSystem.value.includes(name)) removedSystem.value = removedSystem.value.filter((n) => n !== name);
  else removedSystem.value = [...removedSystem.value, name];
}

function toggleTag(name) {
  if (chosenTags.value.includes(name)) chosenTags.value = chosenTags.value.filter((n) => n !== name);
  else chosenTags.value = [...chosenTags.value, name];
}

function normalizeOptions(options) {
  return (options || []).map((o) => (typeof o === "string" ? { value: o, text: o } : o));
}

function colorText(options, value) {
  const hit = normalizeOptions(options).find((o) => o.value === value);
  return hit ? hit.text : value || "";
}

function addTagFromInput() {
  const name = tagFilter.value.trim().replace(/^#+/, "");
  if (!name) return;
  if (!chosenTags.value.includes(name)) chosenTags.value = [...chosenTags.value, name];
  tagFilter.value = "";
}

const tagMap = computed(() =>
  Object.fromEntries((dialog.value?.tags || []).map((t) => [t.name, t]))
);

const restTags = computed(() => {
  const q = tagFilter.value.trim().toLowerCase();
  return (dialog.value?.tags || [])
    .filter((t) => !chosenTags.value.includes(t.name))
    .filter((t) => {
      if (!q) return true;
      if (t.name.toLowerCase().includes(q)) return true;
      const py = String(t.pinyin || "").toLowerCase();
      return py.includes(q);
    });
});

const chosenPreview = computed(() => chosenTags.value.join("、"));

function onKeydown(e) {
  if (e.key === "Escape") {
    e.preventDefault();
    cancel();
  }
}
</script>

<template>
  <div v-if="dialog" class="dlg-mask on" @click.self="cancel" @keydown="onKeydown">
    <div class="dlg" :class="{ 'dlg-wide': dialog.kind === 'tags' }" ref="bodyRef">
      <h3>{{ dialog.title }}</h3>

      <template v-if="dialog.kind === 'prompt'">
        <label v-if="dialog.label">
          {{ dialog.label }}
          <input v-model="promptValue" :placeholder="dialog.placeholder" @keydown.enter.prevent="ok" />
        </label>
        <input
          v-else
          v-model="promptValue"
          :placeholder="dialog.placeholder"
          @keydown.enter.prevent="ok"
        />
      </template>

      <div v-else-if="dialog.kind === 'alert'" class="msg" style="user-select: text; word-break: break-all; font-family: ui-monospace, Consolas, monospace">{{ dialog.message }}</div>
      <div v-else-if="dialog.kind === 'confirm'" class="msg">{{ dialog.message }}</div>

      <div v-else-if="dialog.kind === 'choose'" class="choices">
        <button v-for="(it, i) in dialog.items" :key="i" class="choice" @click="chooseItem(it)">
          <span>{{ it.label }}</span>
          <span v-if="it.hint" class="k">{{ it.hint }}</span>
        </button>
      </div>

      <template v-else-if="dialog.kind === 'form'">
        <template v-for="f in dialog.fields" :key="f.key">
          <div v-if="f.type === 'icon'" class="lab-block">
            <span class="lb">
              {{ f.label }}
              <i v-if="values.color" class="cp-cur" :style="{ background: values.color }"></i>
              <em v-if="values[f.key]" class="ip-preview" :style="{ color: values.color || 'inherit' }">{{ values[f.key] }}</em>
            </span>
            <div class="ip-grid">
              <button
                type="button"
                class="ip"
                :class="{ on: !values[f.key] }"
                :style="{ color: values.color || 'inherit' }"
                @click="values[f.key] = ''"
              >无</button>
              <button
                v-for="ic in ICON_CHOICES"
                :key="ic"
                type="button"
                class="ip"
                :class="{ on: values[f.key] === ic }"
                :style="{ color: values.color || 'inherit' }"
                @click="values[f.key] = ic"
              >{{ ic }}</button>
            </div>
          </div>
          <label v-else-if="f.type === 'select'">
            {{ f.label }}
            <select v-model="values[f.key]">
              <option v-for="o in normalizeOptions(f.options)" :key="o.value" :value="o.value">{{ o.text }}</option>
            </select>
          </label>
          <div v-else-if="f.type === 'color'" class="lab-block">
            <span class="lb">
              {{ f.label }}
              <i class="cp-cur" :style="{ background: values[f.key] || '#4c9aff' }"></i>
              <em class="cp-name">{{ colorText(f.options, values[f.key]) }}</em>
            </span>
            <div class="cp-grid">
              <button
                v-for="o in normalizeOptions(f.options)"
                :key="o.value"
                type="button"
                class="cp"
                :class="{ on: values[f.key] === o.value }"
                :style="{ background: o.value }"
                :title="o.text"
                @click="values[f.key] = o.value"
              ></button>
            </div>
          </div>
          <label v-else>
            {{ f.label }}
            <input v-model="values[f.key]" :placeholder="f.placeholder" />
          </label>
        </template>
      </template>

      <template v-else-if="dialog.kind === 'tags'">
        <div class="tp">
          <input
            class="tp-search"
            v-model="tagFilter"
            placeholder="搜索标签，或输入新标签后回车"
            @keydown.enter.prevent="addTagFromInput"
          />

          <div class="tp-body">
            <div class="tag-group">
              <div class="tg-head">
                <b>已添加</b>
                <span class="tg-count">{{ chosenTags.length }}</span>
                <em v-if="chosenTags.length">点标签可移除</em>
              </div>
              <div v-if="chosenTags.length" class="tp-list">
                <button
                  v-for="t in chosenTags"
                  :key="'on-' + t"
                  class="tp-el on"
                  :style="{ borderColor: (tagMap[t] && tagMap[t].color) || 'var(--accent)' }"
                  :title="`移除「${t}」`"
                  @click="toggleTag(t)"
                >
                  <i
                    v-if="tagMap[t] && tagMap[t].icon"
                    :style="{ color: tagMap[t].color || 'inherit', fontStyle: 'normal', marginRight: '4px' }"
                  >{{ tagMap[t].icon }}</i>
                  {{ t }}<span class="minus">✕</span>
                </button>
              </div>
              <div v-else class="tg-empty">还没有标签，从下面挑几个</div>

              <button
                v-if="dialog.system && dialog.system.length"
                class="sys-toggle"
                :class="{ on: showSystem }"
                @click="showSystem = !showSystem"
              >
                <span class="sys-dot"></span>
                系统标签 {{ dialog.system.length }} 个
                <span v-if="removedSystem.length" class="sys-hint">将移除 {{ removedSystem.length }} 个</span>
                <span class="sys-hint">{{ showSystem ? "隐藏" : "显示" }}</span>
              </button>
              <div v-if="showSystem && dialog.system && dialog.system.length" class="tp-list sys-list">
                <button
                  v-for="name in dialog.system"
                  :key="'sys-' + name"
                  class="tp-el sys"
                  :class="{ off: removedSystem.includes(name) }"
                  :title="removedSystem.includes(name) ? '点击恢复' : '点击移除'"
                  @click="toggleSystem(name)"
                >
                  {{ name }}<span v-if="removedSystem.includes(name)" class="minus">✕</span>
                </button>
              </div>
            </div>

            <div class="tag-group">
              <div class="tg-head">
                <b>未添加</b>
                <span class="tg-count">{{ restTags.length }}</span>
              </div>
              <div class="tp-list">
                <button
                  v-for="t in restTags"
                  :key="'off-' + t.name"
                  class="tp-el"
                  :style="{ borderColor: t.color || 'var(--line)' }"
                  :title="`添加「${t.name}」`"
                  @click="toggleTag(t.name)"
                >
                  <i v-if="t.icon" :style="{ color: t.color || 'inherit', fontStyle: 'normal', marginRight: '4px' }">{{ t.icon }}</i>
                  {{ t.name }}<span v-if="t.count">{{ t.count }}</span>
                </button>
                <span v-if="!restTags.length" class="tp-empty">
                  {{ tagFilter ? "没有匹配的标签，回车可直接新建" : "全部标签都已添加" }}
                </span>
              </div>
            </div>
          </div>
        </div>
      </template>

      <div class="actions">
        <button v-if="dialog.kind !== 'alert'" class="btn" @click="cancel">{{ dialog.cancelText || "取消" }}</button>
        <button
          v-if="dialog.kind !== 'choose'"
          class="btn"
          :class="dialog.danger ? 'danger' : 'primary'"
          @click="ok"
        >{{ dialog.kind === "tags" && chosenTags.length ? `应用 (${chosenTags.length})` : dialog.okText || "确定" }}</button>
      </div>
    </div>
  </div>
</template>
