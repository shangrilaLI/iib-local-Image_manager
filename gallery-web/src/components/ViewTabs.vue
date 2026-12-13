<script setup>
import { nextTick } from "vue";
import { activateTab, closeTab, newTab, state } from "../store";

function contentEl() {
  return document.querySelector(".content");
}

function captureScroll() {
  const tab = state.tabs.find((t) => t.id === state.activeTabId);
  const el = contentEl();
  if (tab && el) tab.state = { ...tab.state, scrollTop: el.scrollTop };
}

async function onActivate(id) {
  if (id === state.activeTabId) return;
  captureScroll();
  activateTab(id);
  const tab = state.tabs.find((t) => t.id === id);
  const top = (tab && tab.state.scrollTop) || 0;
  await nextTick();
  if (contentEl()) contentEl().scrollTop = top;
  setTimeout(() => {
    if (contentEl()) contentEl().scrollTop = top;
  }, 260);
}

function onCreate() {
  captureScroll();
  newTab();
  nextTick(() => {
    if (contentEl()) contentEl().scrollTop = 0;
  });
}

function onClose(id) {
  captureScroll();
  closeTab(id);
}
</script>

<template>
  <div class="viewtabs">
    <div
      v-for="t in state.tabs"
      :key="t.id"
      class="vt"
      :class="{ on: t.id === state.activeTabId }"
      :title="t.title"
      @click="onActivate(t.id)"
    >
      <span class="nm">{{ t.title }}</span>
      <span v-if="state.tabs.length > 1" class="x" @click.stop="onClose(t.id)">✕</span>
    </div>
    <div class="vt new" title="新标签页" @click="onCreate">＋</div>
  </div>
</template>
