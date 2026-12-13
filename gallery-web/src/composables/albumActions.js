import { api } from "../api";
import {
  loadAlbums,
  navigate,
  openCtx,
  state,
  toast,
  uiChoose,
  uiConfirm,
  uiForm,
  uiPrompt,
} from "../store";
import { ALBUM_COLORS } from "../utils";

export async function refreshAlbums() {
  await loadAlbums();
}

export async function editAlbumFlow(album) {
  const form = await uiForm("编辑相册", [
    { key: "name", label: "名称", value: album.name },
    { key: "description", label: "描述", value: album.description || "" },
    { key: "color", label: "颜色", type: "select", value: album.color || "#4c9aff", options: ALBUM_COLORS },
    { key: "icon", label: "图标", type: "icon", value: album.icon || "▢" },
  ]);
  if (!form) return;
  const name = (form.name || "").trim();
  if (!name) return toast("名称不能为空");
  await api.updateAlbum(album.id, { ...form, name });
  toast("已保存");
  await refreshAlbums();
}

export async function deleteAlbumFlow(album) {
  if (!(await uiConfirm("删除相册", "只删分组，图片文件不受影响", { danger: true }))) return;
  await api.deleteAlbum(album.id);
  toast("相册已删除");
  await refreshAlbums();
  if (state.view === "album" && state.albumId === album.id) {
    navigate({ view: "gallery", albumId: null, albumName: "" });
  }
}

export async function setCoverFlow(album) {
  const data = await api.albumPhotos(album.id, { limit: 1 });
  const first = (data.items || [])[0];
  if (!first) return toast("相册里还没有图");
  await api.updateAlbum(album.id, { cover_image_id: first.id });
  toast("封面已更新");
  await refreshAlbums();
}

export async function newSubFlow(album) {
  const name = await uiPrompt("新建子相册", "", "名称");
  if (!name) return;
  await api.createAlbum({ name, parent_id: album.id });
  toast("子相册已创建");
  await refreshAlbums();
}

export function albumMenuItems(album) {
  const items = [
    { label: "打开", run: () => navigate({ view: "album", albumId: album.id, albumName: album.name }) },
  ];
  if (album.kind === "smart") {
    items.push({ label: "编辑规则…", run: () => (state.ruleEditor = { open: true, album }) });
  } else {
    items.push({ label: "用最新一张当封面", run: () => setCoverFlow(album) });
    items.push({ label: "新建子相册…", run: () => newSubFlow(album) });
  }
  items.push({ label: "编辑…", run: () => editAlbumFlow(album) });
  items.push("-");
  items.push({ label: "删除相册", danger: true, run: () => deleteAlbumFlow(album) });
  return items;
}

export function openAlbumMenu(event, album) {
  openCtx(event.clientX, event.clientY, albumMenuItems(album));
}

export function folderMenuItems(path, name) {
  return [
    { label: `在库中打开「${name}」`, run: () => navigate({ view: "folders", folderPath: path }) },
    { label: "打开路径", run: () => api.reveal(path, false) },
    { label: "复制路径", run: () => navigator.clipboard?.writeText(path) },
    "-",
    {
      label: "筛选此目录（含子目录）",
      run: () => navigate({ view: "timeline", q: "", filters: { ...state.filters, root: path } }),
    },
    { label: "整个文件夹加入相册…", run: () => addFolderToAlbumFlow(path, name) },
    { label: "用此文件夹新建相册…", run: () => albumFromFolderFlow(path, name) },
    "-",
    {
      label: "扫描此目录",
      run: async () => {
        const roots = (state.roots || []).map((r) => r.path);
        const root = roots.find((r) => path === r || path.startsWith(r.replace(/[\\/]+$/, "") + "\\"));
        const res = await api.scan(root || undefined);
        toast(res.started ? (root ? "已开始扫描所在根目录" : "已开始扫描全部根目录") : "扫描未启动");
      },
    },
  ];
}

export async function addFolderToAlbumFlow(path, name) {
  const albums = (await loadAlbums()).filter((a) => a.kind !== "smart");
  const album = await uiChoose(
    "整个文件夹加入哪个相册？",
    albums.map((a) => ({ label: a.name, hint: `${a.count} 张`, value: a }))
  );
  if (!album) return;
  const r = await api.addFolderToAlbum(album.id, { path, recursive: true });
  toast(r.matched ? `匹配 ${r.matched} 张，新增 ${r.added} 张` : "目录下没有已入库图片");
}

export async function albumFromFolderFlow(path, name) {
  const albumName = await uiPrompt("用此文件夹新建相册", name, "相册名", "会把该目录（含子目录）的图片加进去");
  if (!albumName) return;
  const r = await api.albumFromFolder(albumName, { path, recursive: true });
  toast(`已新建「${r.name}」，加入 ${r.added} 张`);
  await loadAlbums();
}

export function openFolderMenu(event, path, name) {
  openCtx(event.clientX, event.clientY, folderMenuItems(path, name));
}
