import { api, downloadUrl } from "../api";
import {
  applyTagPatch,
  clearSelection,
  loadAlbums,
  loadTags,
  openCtx,
  patchPhotoTags,
  state,
  toast,
  uiChoose,
  uiConfirm,
  uiPrompt,
  uiTagPicker,
} from "../store";

export async function runWd14(p) {
  state.wd14 = { open: true, imageId: p.id, title: p.name, items: [], selected: [] };
  try {
    const r = await api.wd14Preview(p.id);
    if (!r.items || !r.items.length) {
      state.wd14.open = false;
      toast("没有识别到标签");
      return;
    }
    state.wd14 = { open: true, imageId: p.id, title: p.name, items: r.items, selected: [] };
  } catch (err) {
    state.wd14.open = false;
    toast(err.message || "WD14 运行失败");
  }
}

export function makePhotoActions(getPhotos, reload) {
  function openPhoto(p) {
    const list = getPhotos();
    const index = list.findIndex((x) => x.id === p.id);
    state.detail = { open: true, items: list, index: Math.max(0, index) };
  }

  async function showDups(p) {
    const data = await api.duplicatesOf(p.id);
    if (!data.items || !data.items.length) return toast("没有重复项");
    state.detail = { open: true, items: data.items, index: 0 };
  }

  async function favorite(p) {
    p.favorite = !p.favorite;
    try {
      await api.rating({ ids: [p.id], favorite: p.favorite });
    } catch (err) {
      p.favorite = !p.favorite;
      toast(err.message);
    }
  }

  async function setStars(p, n) {
    const prev = p.stars;
    p.stars = p.stars === n ? 0 : n;
    try {
      await api.rating({ ids: [p.id], stars: p.stars });
    } catch (err) {
      p.stars = prev;
      toast(err.message);
    }
  }

  async function editTags(p) {
    const tags = await loadTags();
    const typeOf = Object.fromEntries(tags.map((t) => [t.name, t.type]));
    const allNames = p.tags || [];
    const customNames = allNames.filter((n) => ["custom", "ai"].includes(typeOf[n]));
    const systemNames = allNames.filter((n) => !["custom", "ai"].includes(typeOf[n]));
    const res = await uiTagPicker("编辑标签", tags, customNames, systemNames);
    if (!res) return;
    const chosen = new Set(res.names || []);
    const current = new Set(customNames);
    const add = [...chosen].filter((n) => !current.has(n));
    const remove = [...new Set([...current].filter((n) => !chosen.has(n)).concat(res.removed || []))];
    if (!add.length && !remove.length) return;
    await api.batch({ ids: [p.id], add_tags: add, remove_tags: remove });
    applyTagPatch(p, add, remove);
    patchPhotoTags([p.id], add, remove);
    toast("标签已更新");
    await loadTags();
  }

  function selectedIds() {
    return [...state.selection];
  }

  function updateSelectedPhotos(ids, patch) {
    const wanted = new Set(ids);
    for (const photo of state.photos || []) {
      if (wanted.has(photo.id)) Object.assign(photo, patch);
    }
  }

  async function batchAddToAlbum() {
    const ids = selectedIds();
    if (!ids.length) return;
    const albums = (await loadAlbums()).filter((a) => a.kind !== "smart");
    const album = await uiChoose(
      "加入哪个相册？",
      albums.map((a) => ({ label: a.name, hint: `${a.count} 张`, value: a }))
    );
    if (!album) return;
    const r = await api.addAlbumMembers(album.id, ids);
    if (!r.added) {
      toast("加入失败：图片索引可能已变化，请刷新后重试");
      window.dispatchEvent(new CustomEvent("iib:data-changed"));
      return;
    }
    toast(`已把 ${ids.length} 张加入「${album.name}」`);
    clearSelection();
    await loadAlbums();
    window.dispatchEvent(new CustomEvent("iib:data-changed"));
  }

  async function batchMoveToAlbum() {
    const ids = selectedIds();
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
    toast(`已把 ${ids.length} 张移动到「${target.name}」`);
    clearSelection();
    await loadAlbums();
    window.dispatchEvent(new CustomEvent("iib:data-changed"));
    await reload();
  }

  async function batchMoveToFolder() {
    const ids = selectedIds();
    if (!ids.length) return;
    const dest = await uiPrompt("移动到文件夹", state.folderPath || "", "目 录");
    if (!dest) return;
    const r = await api.move({ ids, dest });
    if (r.errors && r.errors.length) return toast(r.errors[0].error || "移动失败");
    toast(`已移动 ${ids.length} 张`);
    clearSelection();
    window.dispatchEvent(new CustomEvent("iib:data-changed"));
    await reload();
  }

  async function batchEditTags() {
    const ids = selectedIds();
    if (!ids.length) return;
    const photos = ids.map((id) => state.photos.find((p) => p.id === id)).filter(Boolean);
    const tags = await loadTags();
    const typeOf = Object.fromEntries(tags.map((tag) => [tag.name, tag.type]));
    const current = new Set();
    const systemSet = new Set();
    photos.forEach((photo) => {
      (photo.tags || []).forEach((name) => {
        if (["custom", "ai"].includes(typeOf[name])) current.add(name);
        else systemSet.add(name);
      });
    });
    const res = await uiTagPicker("编辑标签", tags, [...current], [...systemSet]);
    if (!res) return;
    const chosen = new Set(res.names || []);
    const remove = [...new Set([...current].filter((n) => !chosen.has(n)).concat(res.removed || []))];
    const add = [...chosen];
    await api.batch({ ids, add_tags: add, remove_tags: remove });
    patchPhotoTags(ids, add, remove);
    toast(`已更新 ${ids.length} 张的标签`);
    await loadTags();
    clearSelection();
  }

  async function batchWd14() {
    const ids = selectedIds();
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

  async function batchFavorite() {
    const ids = selectedIds();
    if (!ids.length) return;
    await api.rating({ ids, favorite: true });
    updateSelectedPhotos(ids, { favorite: true });
    toast(`已收藏 ${ids.length} 张`);
    clearSelection();
  }

  async function batchStars() {
    const ids = selectedIds();
    if (!ids.length) return;
    const value = await uiChoose(
      "设置星级",
      [0, 1, 2, 3, 4, 5].map((n) => ({
        label: n === 0 ? "未评分" : "★".repeat(n) + ` ${n} 星`,
        value: n,
      }))
    );
    if (value === null) return;
    await api.rating({ ids, stars: value });
    updateSelectedPhotos(ids, { stars: value });
    toast(`已设置 ${ids.length} 张的星级`);
    clearSelection();
  }

  function batchDownload() {
    const ids = selectedIds();
    if (!ids.length) return;
    window.open(downloadUrl(ids, null, `iib-${ids.length}`), "_blank");
  }

  async function batchRecycle() {
    const ids = selectedIds();
    if (!ids.length) return;
    if (!(await uiConfirm("移到回收站", `把选中的 ${ids.length} 张移入回收站？`, { danger: true }))) {
      return;
    }
    await api.recyclePhotos({ ids });
    toast(`已移入回收站 ${ids.length} 张`);
    clearSelection();
    await loadAlbums();
    window.dispatchEvent(new CustomEvent("iib:data-changed"));
    await reload();
  }

  function batchMenu() {
    const ids = selectedIds();
    return [
      { label: `已选 ${ids.length} 张`, disabled: true },
      "-",
      state.view === "album" && state.albumId
        ? { label: "移动到相册…", run: batchMoveToAlbum }
        : { label: "加入相册…", run: batchAddToAlbum },
      { label: "移动到文件夹…", run: batchMoveToFolder },
      { label: "编辑标签…", run: batchEditTags },
      { label: "WD14 反推标签…", run: batchWd14 },
      { label: "收藏", run: batchFavorite },
      { label: "设为星级…", run: batchStars },
      { label: "下载", run: batchDownload },
      "-",
      { label: "移到回收站", danger: true, run: batchRecycle },
      { label: "取消选择", run: () => clearSelection() },
    ];
  }

  function menu(p) {
    return [
      { label: "打开", run: () => openPhoto(p) },
      { label: p.favorite ? "取消收藏" : "收藏", run: () => favorite(p) },
      { label: "编辑标签…", run: () => editTags(p) },
      { label: "WD14 反推标签…", run: () => runWd14(p) },
      {
        label: "加入相册…",
        run: async () => {
          const albums = (await loadAlbums()).filter((a) => a.kind !== "smart");
          const album = await uiChoose(
            "加入哪个相册？",
            albums.map((a) => ({ label: a.name, hint: `${a.count} 张`, value: a }))
          );
          if (!album) return;
          const r = await api.addAlbumMembers(album.id, [p.id]);
          if (!r.added) {
            toast("加入失败：图片索引可能已变化，请刷新后重试");
            window.dispatchEvent(new CustomEvent("iib:data-changed"));
            return;
          }
          toast(`已加入「${album.name}」`);
          await loadAlbums();
          window.dispatchEvent(new CustomEvent("iib:data-changed"));
        },
      },
      ...(state.view === "album" && state.albumId
        ? [{
            label: "移出当前相册",
            run: async () => {
              await api.removeAlbumMembers(state.albumId, [p.id]);
              toast("已移出当前相册");
              await loadAlbums();
              window.dispatchEvent(new CustomEvent("iib:data-changed"));
              await reload();
            },
          }]
        : []),
      "-",
      { label: "打开所在文件夹", run: () => api.reveal(p.path) },
      {
        label: state.view === "album" && state.albumId ? "移动到相册…" : "移动到…",
        run: async () => {
          if (state.view === "album" && state.albumId) {
            const albums = (await loadAlbums()).filter(
              (a) => a.kind !== "smart" && a.id !== state.albumId
            );
            if (!albums.length) return toast("没有其他手动相册");
            const target = await uiChoose(
              "移动到哪个相册？",
              albums.map((a) => ({ label: a.name, hint: `${a.count} 张`, value: a }))
            );
            if (!target) return;
            await api.addAlbumMembers(target.id, [p.id]);
            await api.removeAlbumMembers(state.albumId, [p.id]);
            toast(`已移动到「${target.name}」`);
            await loadAlbums();
            window.dispatchEvent(new CustomEvent("iib:data-changed"));
            await reload();
            return;
          }
          const dest = await uiPrompt("移动到文件夹", p.dir, "目 录");
          if (!dest || dest === p.dir) return;
          const r = await api.move({ ids: [p.id], dest });
          if (r.errors && r.errors.length) return toast(r.errors[0].error || "移动失败");
          toast("已移动");
          await reload();
        },
      },
      { label: "复制路径", run: () => navigator.clipboard?.writeText(p.path) },
      {
        label: "重命名…",
        run: async () => {
          const name = await uiPrompt("重命名文件", p.name, "文件名");
          if (!name || name === p.name) return;
          await api.rename({ id: p.id, name });
          toast("已重命名");
          await reload();
        },
      },
      "-",
      {
        label: "移到回收站",
        danger: true,
        run: async () => {
          if (!(await uiConfirm("移到回收站", "可以在回收站恢复", { danger: true }))) return;
          await api.recyclePhotos({ ids: [p.id] });
          toast("已移入回收站");
          await loadAlbums();
          window.dispatchEvent(new CustomEvent("iib:data-changed"));
          await reload();
        },
      },
    ];
  }

  function onCtx(e, p) {
    openCtx(e.clientX, e.clientY, state.selection.size > 1 ? batchMenu() : menu(p));
  }

  return { openPhoto, showDups, favorite, setStars, editTags, onCtx, menu };
}
