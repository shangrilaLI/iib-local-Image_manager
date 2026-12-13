<script setup>
import { computed, provide } from "vue";
import { state } from "../store";
import GalleryView from "../views/GalleryView.vue";
import TimelineView from "../views/TimelineView.vue";
import AlbumView from "../views/AlbumView.vue";
import FoldersView from "../views/FoldersView.vue";
import TagsView from "../views/TagsView.vue";
import DupesView from "../views/DupesView.vue";
import RecycleView from "../views/RecycleView.vue";
import StatsView from "../views/StatsView.vue";
import SettingsView from "../views/SettingsView.vue";

const views = {
  gallery: GalleryView,
  timeline: TimelineView,
  album: AlbumView,
  folders: FoldersView,
  tags: TagsView,
  dupes: DupesView,
  recycle: RecycleView,
  stats: StatsView,
  settings: SettingsView,
};

const props = defineProps({
  tab: { type: Object, required: true },
});

provide("tabId", props.tab.id);

const route = computed(() => {
  const active = props.tab.id === state.activeTabId;
  return {
    view: active ? state.view : props.tab.state.view,
    albumId: active ? state.albumId : props.tab.state.albumId,
    folderPath: active ? state.folderPath : props.tab.state.folderPath,
  };
});

const view = computed(() => views[route.value.view] || GalleryView);
const routeKey = computed(
  () => `${route.value.view}|${route.value.albumId || ""}|${route.value.folderPath || ""}`
);
</script>

<template>
  <component :is="view" :key="routeKey" />
</template>
