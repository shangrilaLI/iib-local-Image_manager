import { api } from "../api";
import {
  applyTagPatch,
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
      { label: "打开所在文件夹", run: () => api.reveal(p.path) },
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
    openCtx(e.clientX, e.clientY, menu(p));
  }

  return { openPhoto, showDups, favorite, setStars, editTags, onCtx, menu };
}
