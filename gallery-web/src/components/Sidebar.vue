<script setup>
import { computed } from "vue";
import { navigate, state, toast, toggleSidebar } from "../store";
import { api } from "../api";
import { openAlbumMenu, openFolderMenu } from "../composables/albumActions";
import { fmtCount } from "../utils";
import { t } from "../i18n";

const tr = (k) => t(k, state.lang);

const albumRows = computed(() => {
  const byParent = new Map();
  state.albums.forEach((a) => {
    const key = a.parent_id || 0;
    if (!byParent.has(key)) byParent.set(key, []);
    byParent.get(key).push(a);
  });
  const rows = [];
  const walk = (parent, depth) => {
    (byParent.get(parent) || []).forEach((a) => {
      rows.push({ ...a, depth });
      walk(a.id, depth + 1);
    });
  };
  walk(0, 0);
  return rows;
});

const folderRows = computed(() => {
  const rows = [];
  const walk = (path, depth) => {
    (state.folderTree[path] || []).forEach((c) => {
      rows.push({ ...c, depth });
      if (state.folderOpen.has(c.path)) walk(c.path, depth + 1);
    });
  };
  state.roots.filter((r) => !r.disabled).forEach((r) => {
    rows.push({ path: r.path, name: r.name, count: r.count, color: r.color, depth: 0, isRoot: true });
    if (state.folderOpen.has(r.path)) walk(r.path, 1);
  });
  return rows;
});

async function toggleFolder(path) {
  if (state.folderOpen.has(path)) {
    state.folderOpen.delete(path);
    return;
  }
  if (!state.folderTree[path]) {
    try {
      const data = await api.folders(path);
      state.folderTree[path] = data.items || [];
    } catch (err) {
      toast(err.message);
      return;
    }
  }
  state.folderOpen.add(path);
}

function onDragOver(e) {
  e.preventDefault();
  e.dataTransfer.dropEffect = "copy";
}

async function onDrop(e, album) {
  e.preventDefault();
  const raw = e.dataTransfer.getData("text/iib-photos");
  if (!raw) return;
  const ids = JSON.parse(raw);
  if (!ids.length) return;
  if (album.kind === "smart") return toast("智能相册不能手动加图");
  await api.addAlbumMembers(album.id, ids);
  toast(`已加入「${album.name}」 ${ids.length} 张`);
  state.selection.clear();
  const data = await api.albums();
  state.albums = data.items || [];
}

function go(key, e) {
  navigate({ view: key, q: "", albumId: null, albumName: "" }, { newTab: e && (e.ctrlKey || e.metaKey) });
}

function openAlbum(a, e) {
  navigate(
    { view: "album", albumId: a.id, albumName: a.name },
    { newTab: e && (e.ctrlKey || e.metaKey) }
  );
}

function openFolder(path, e) {
  navigate({ view: "folders", folderPath: path }, { newTab: e && (e.ctrlKey || e.metaKey) });
}

/* 文件管理器式交互：单击选择，双击展开/折叠 */
let folderClickTimer = null;

function onFolderClick(f, e) {
  if (e.ctrlKey || e.metaKey) {
    folderClickTimer = null;
    openFolder(f.path, e);
    return;
  }
  clearTimeout(folderClickTimer);
  folderClickTimer = setTimeout(() => openFolder(f.path, e), 180);
}

function onFolderDblClick(f, e) {
  clearTimeout(folderClickTimer);
  openFolder(f.path, e);
  toggleFolder(f.path);
}
</script>

<template>
  <aside class="side">
    <div class="brand">
      <span class="dot"></span><span class="bt">本地图库</span>
      <button class="side-toggle" :title="state.sideMini || state.drawer ? '展开侧栏' : '收起侧栏'" @click="toggleSidebar">
        {{ state.sideMini ? "»" : "«" }}
      </button>
    </div>
    <nav class="nav">
      <div class="item" :class="{ active: state.view === 'timeline' }" @click="go('timeline', $event)">
        <span class="ic">◷</span><span class="lbl">{{ tr('nav.timeline') }}</span>
      </div>

      <h6
        class="sect-link"
        :class="{ active: state.view === 'gallery' }"
        title="查看全部相册"
        @click="go('gallery', $event)"
      >
        <span class="ic">▦</span><span class="lbl">{{ tr('nav.albums') }}</span>
        <span class="cnt">{{ fmtCount(state.albums.length) }}</span>
      </h6>
      <div
        v-for="a in albumRows"
        :key="a.id"
        class="item"
        :class="{ active: state.view === 'album' && state.albumId === a.id }"
        :style="{ paddingLeft: 22 + a.depth * 14 + 'px' }"
        :title="a.name"
        @click="openAlbum(a, $event)"
        @contextmenu.prevent="openAlbumMenu($event, a)"
        @dragover="onDragOver"
        @drop="onDrop($event, a)"
      >
        <span class="ic" :style="{ color: a.color }">{{ a.icon || (a.kind === 'smart' ? '◇' : '▢') }}</span>
        <span class="lbl">{{ a.name }}</span>
        <span class="cnt">{{ fmtCount(a.count) }}</span>
      </div>

      <h6
        class="sect-link"
        :class="{ active: state.view === 'folders' }"
        title="浏览文件夹"
        @click="openFolder('', $event)"
      >
        <span class="ic">▤</span><span class="lbl">{{ tr('nav.folders') }}</span>
      </h6>
      <div
        v-for="f in folderRows"
        :key="f.path"
        class="item"
        :class="{ active: state.view === 'folders' && state.folderPath === f.path }"
        :style="{ paddingLeft: 22 + f.depth * 14 + 'px' }"
        :title="f.name"
        @click="onFolderClick(f, $event)"
        @dblclick="onFolderDblClick(f, $event)"
        @contextmenu.prevent="openFolderMenu($event, f.path, f.name)"
      >
        <span
          class="car"
          style="width: 12px; color: var(--dim); flex: none; cursor: pointer"
          @click.stop="toggleFolder(f.path)"
          @dblclick.stop.prevent
        >{{ state.folderOpen.has(f.path) ? "▾" : "▸" }}</span>
        <span class="swatch" :style="{ background: f.color || '#6a7484' }"></span>
        <span class="lbl">{{ f.name }}</span>
        <span class="cnt">{{ fmtCount(f.count) }}</span>
      </div>

      <h6 class="sect-label">{{ tr('sec.other') }}</h6>
      <div class="item" :class="{ active: state.view === 'tags' }" @click="go('tags', $event)">
        <span class="ic">🏷</span><span class="lbl">{{ tr('nav.tags') }}</span>
      </div>
      <div class="item" :class="{ active: state.view === 'dupes' }" @click="go('dupes', $event)">
        <span class="ic">⧉</span><span class="lbl">{{ tr('nav.dupes') }}</span>
      </div>
      <div class="item" :class="{ active: state.view === 'recycle' }" @click="go('recycle', $event)">
        <span class="ic">♻</span><span class="lbl">{{ tr('nav.recycle') }}</span>
      </div>
    </nav>
    <div class="side-foot">
      <div class="item" :class="{ active: state.view === 'stats' }" @click="go('stats', $event)">
        <span class="ic">▥</span><span class="lbl">{{ tr('nav.stats') }}</span>
      </div>
      <div class="item" :class="{ active: state.view === 'settings' }" @click="go('settings', $event)">
        <span class="ic">⚙</span><span class="lbl">{{ tr('nav.settings') }}</span>
      </div>
    </div>
  </aside>
</template>
