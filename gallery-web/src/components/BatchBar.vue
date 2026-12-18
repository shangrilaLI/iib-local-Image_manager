<script setup>
import { clearSelection, loadAlbums, loadTags, patchPhotoTags, state, toast, uiChoose, uiPrompt, uiTagPicker } from "../store";
import { api, downloadUrl } from "../api";

async function addToAlbum() {
  const albums = (await loadAlbums()).filter((a) => a.kind !== "smart");
  const album = await uiChoose(
    "加入哪个相册？",
    albums.map((a) => ({ label: a.name, hint: `${a.count} 张`, value: a }))
  );
  if (!album) return;
  const r = await api.addAlbumMembers(album.id, [...state.selection]);
  if (!r.added) {
    toast("加入失败：图片索引可能已变化，请刷新后重试");
    window.dispatchEvent(new CustomEvent("iib:data-changed"));
    return;
  }
  toast(`已加入「${album.name}」`);
  clearSelection();
  await loadAlbums();
}

async function moveToAlbum() {
  const ids = [...state.selection];
  if (!ids.length) return;
  const albums = (await loadAlbums()).filter(
    (a) => a.kind !== "smart" && a.id !== state.albumId
  );
  if (!albums.length) return toast("没有其他手动相册");
  const target = await uiChoose(
    "移动到哪个相册？",
    albums.map((a) => ({ label: a.name, hint: `${a.count} 张`, value: a }))
  );
  if (!target) return;
  const r = await api.addAlbumMembers(target.id, ids);
  if (!r.added) {
    toast("移动失败：图片索引可能已变化，请刷新后重试");
    window.dispatchEvent(new CustomEvent("iib:data-changed"));
    return;
  }
  await api.removeAlbumMembers(state.albumId, ids);
  toast(`已移动到「${target.name}」`);
  clearSelection();
  await loadAlbums();
  window.dispatchEvent(new CustomEvent("iib:data-changed"));
}

async function moveToFolder() {
  const ids = [...state.selection];
  if (!ids.length) return;
  const dest = await uiPrompt("移动到文件夹", state.folderPath || "", "目 录");
  if (!dest) return;
  const r = await api.move({ ids, dest });
  if (r.errors && r.errors.length) return toast(r.errors[0].error || "移动失败");
  toast(`已移动 ${ids.length} 张`);
  clearSelection();
  window.dispatchEvent(new CustomEvent("iib:data-changed"));
}

async function runWd14Batch() {
  const ids = [...state.selection];
  if (!ids.length) return;
  toast(`正在分析 ${ids.length} 张图片的共同标签…`);
  try {
    const r = await api.wd14PreviewBatch(ids);
    if (!r.items || !r.items.length) {
      toast("这些图片没有共同标签");
      return;
    }
    state.wd14 = {
      open: true,
      mode: "batch",
      ids,
      total: r.total,
      perImage: r.per_image || {},
      items: r.items,
      title: `${r.total} 张图片`,
      selected: [],
    };
  } catch (err) {
    toast(err.message || "WD14 运行失败");
  }
}

async function editTags() {
  const ids = [...state.selection];
  const photos = ids.map((id) => state.photos.find((p) => p.id === id)).filter(Boolean);
  const tags = await loadTags();
  const typeOf = Object.fromEntries(tags.map((t) => [t.name, t.type]));
  const current = new Set();
  const systemSet = new Set();
  photos.forEach((p) => {
    (p.tags || []).forEach((n) => {
      if (["custom", "ai"].includes(typeOf[n])) current.add(n);
      else systemSet.add(n);
    });
  });
  const res = await uiTagPicker("编辑标签", tags, [...current], [...systemSet]);
  if (!res) return;
  const chosen = new Set(res.names || []);
  const remove = [...new Set([...current].filter((n) => !chosen.has(n)).concat(res.removed || []))];
  const needChange = photos.some((p) => {
    const own = new Set((p.tags || []).filter((n) => ["custom", "ai"].includes(typeOf[n])));
    return [...chosen].some((n) => !own.has(n)) || [...own].some((n) => !chosen.has(n));
  });
  if (!needChange && !remove.length) return;
  const add = [...chosen];
  await api.batch({ ids, add_tags: add, remove_tags: remove });
  patchPhotoTags(ids, add, remove);
  toast(`已更新 ${ids.length} 张的标签`);
  await loadTags();
  clearSelection();
}

async function fav() {
  await api.rating({ ids: [...state.selection], favorite: true });
  toast("已收藏");
  clearSelection();
}

async function stars() {
  const value = await uiChoose(
    "设置星级",
    [0, 1, 2, 3, 4, 5].map((n) => ({
      label: n === 0 ? "未评分" : "★".repeat(n) + ` ${n} 星`,
      value: n,
    }))
  );
  if (value === null) return;
  await api.rating({ ids: [...state.selection], stars: value });
  clearSelection();
}

function downloadSelected() {
  const ids = [...state.selection];
  if (!ids.length) return;
  window.open(downloadUrl(ids, null, `iib-${ids.length}`), "_blank");
}

async function removeFromAlbum() {
  const ids = [...state.selection];
  if (!ids.length) return;
  await api.removeAlbumMembers(state.albumId, ids);
  toast(`已从相册移出 ${ids.length} 张`);
  clearSelection();
  window.dispatchEvent(new CustomEvent("iib:data-changed"));
}

async function recycle() {
  const ids = [...state.selection];
  if (!ids.length) return;
  await api.recyclePhotos({ ids });
  toast(`已移入回收站 ${ids.length} 张`);
  clearSelection();
}
</script>

<template>
  <div class="batchbar" :class="{ on: state.selection.size > 0 }">
    <span class="n">已选 {{ state.selection.size }} 张</span>
    <button v-if="state.view === 'album' && state.albumId" class="btn" @click="removeFromAlbum">－ 移出相册</button>
    <button v-if="state.view === 'album' && state.albumId" class="btn" @click="moveToAlbum">↗ 移动到相册</button>
    <button v-else class="btn" @click="addToAlbum">＋ 加入相册</button>
    <button v-if="state.view === 'folders'" class="btn" @click="moveToFolder">↗ 移动到…</button>
    <button class="btn" @click="editTags">编辑标签</button>
    <button class="btn" @click="runWd14Batch">WD14 反推</button>
    <button class="btn" @click="fav">♡ 收藏</button>
    <button class="btn" @click="stars">★ 打分</button>
    <button class="btn" @click="downloadSelected">⤓ 下载</button>
    <button class="btn danger" @click="recycle">♻ 删除</button>
    <button class="btn" @click="clearSelection">取消选择</button>
  </div>
</template>
