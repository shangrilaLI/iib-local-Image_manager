const API = "/api/v1";

async function request(path, options = {}) {
  const res = await fetch(`${API}${path}`, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!res.ok) {
    const detail = await res.json().catch(() => ({}));
    throw new Error(detail.detail || `HTTP ${res.status}`);
  }
  return res.json();
}

const qs = (params = {}) => {
  const sp = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== "" && v !== null && v !== undefined && v !== false) sp.set(k, v);
  });
  const s = sp.toString();
  return s ? `?${s}` : "";
};

export const api = {
  photos: (params) => request(`/photos${qs(params)}`),
  photo: (id) => request(`/photos/${id}`),
  timeline: (params) => request(`/timeline${qs(params)}`),
  search: (params) => request(`/search${qs(params)}`),
  rating: (payload) => request("/photos/rating", { method: "POST", body: JSON.stringify(payload) }),
  batch: (payload) => request("/photos/batch", { method: "POST", body: JSON.stringify(payload) }),
  move: (payload) => request("/photos/move", { method: "POST", body: JSON.stringify(payload) }),
  rename: (payload) => request("/photos/rename", { method: "POST", body: JSON.stringify(payload) }),
  recyclePhotos: (payload) => request("/photos/recycle", { method: "POST", body: JSON.stringify(payload) }),
  duplicatesOf: (id) => request(`/photos/${id}/duplicates`),
  similar: (id, threshold = 8, limit = 60) => request(`/photos/${id}/similar${qs({ threshold, limit })}`),

  albums: () => request("/albums"),
  createAlbum: (payload) => request("/albums", { method: "POST", body: JSON.stringify(payload) }),
  updateAlbum: (id, payload) => request(`/albums/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  deleteAlbum: (id) => request(`/albums/${id}`, { method: "DELETE" }),
  albumPhotos: (id, params) => request(`/albums/${id}/photos${qs(params)}`),
  addAlbumMembers: (id, ids) => request(`/albums/${id}/photos`, { method: "POST", body: JSON.stringify({ ids }) }),
  removeAlbumMembers: (id, ids) => request(`/albums/${id}/photos`, { method: "DELETE", body: JSON.stringify({ ids }) }),
  addFolderToAlbum: (id, payload) => request(`/albums/${id}/add-folder`, { method: "POST", body: JSON.stringify(payload) }),
  albumFromFolder: (name, payload) => request(`/albums/from-folder${qs({ name })}`, { method: "POST", body: JSON.stringify(payload) }),
  albumOrder: (id, ids) => request(`/albums/${id}/order`, { method: "POST", body: JSON.stringify({ ids }) }),
  exportAlbum: (id, dest) =>
    request(`/albums/${id}/export`, { method: "POST", body: JSON.stringify({ dest }) }),
  rulePreview: (rule) => request("/albums/rule/preview", { method: "POST", body: JSON.stringify({ rule }) }),

  roots: () => request("/library/roots"),
  addRoot: (payload) => request("/library/roots", { method: "POST", body: JSON.stringify(payload) }),
  updateRoot: (payload) => request("/library/roots", { method: "PATCH", body: JSON.stringify(payload) }),
  removeRoot: (path, purge = true) => request(`/library/roots${qs({ path, purge: purge ? 1 : 0 })}`, { method: "DELETE" }),
  scan: (root) => request("/library/scan", { method: "POST", body: root ? JSON.stringify({ root }) : undefined }),
  dbPath: () => request("/library/db-path"),
  setDbPath: (path) => request("/library/db-path", { method: "POST", body: JSON.stringify({ path }) }),
  pickFolder: () => request("/library/roots/pick-folder", { method: "POST" }),
  scanStatus: () => request("/library/scan/status"),
  scanPause: () => request("/library/scan/pause", { method: "POST" }),
  scanResume: () => request("/library/scan/resume", { method: "POST" }),
  syncMeta: (params) => request(`/index/sync-meta${qs(params)}`, { method: "POST" }),
  rebuildIndex: () => request("/index/rebuild", { method: "POST" }),
  watchStatus: () => request("/library/watch/status"),
  scheduler: () => request("/index/scheduler"),
  changes: (since) => request(`/library/changes${qs({ since })}`),
  folders: (path) => request(`/folders${qs({ path })}`),

  duplicates: () => request("/duplicates"),
  computeDuplicates: (limit = 300) => request(`/duplicates/compute${qs({ limit })}`, { method: "POST" }),
  similarGroups: (threshold = 8, minSize = 2) =>
    request(`/similar/groups${qs({ threshold, min_size: minSize })}`),
  uploadSimilar: async (file, threshold = 8) => {
    const fd = new FormData();
    fd.append("file", file);
    const res = await fetch(`${API}/search/similar${qs({ threshold, limit: 60 })}`, {
      method: "POST",
      body: fd,
    });
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || `HTTP ${res.status}`);
    return res.json();
  },

  recycle: () => request("/recycle"),
  restore: (ids) => request("/recycle/restore", { method: "POST", body: JSON.stringify({ ids }) }),
  purge: (ids) => request("/recycle/purge", { method: "POST", body: JSON.stringify({ ids }) }),
  rebuildRecycle: () => request("/recycle/rebuild", { method: "POST" }),

  tags: () => request("/tags"),
  createTag: (payload) => request("/tags", { method: "POST", body: JSON.stringify(payload) }),
  updateTag: (name, payload) =>
    request(`/tags/${encodeURIComponent(name)}`, { method: "PATCH", body: JSON.stringify(payload) }),
  deleteTag: (name, force = false) =>
    request(`/tags/${encodeURIComponent(name)}${force ? "?force=1" : ""}`, { method: "DELETE" }),
  presetTags: () => request("/tags/preset", { method: "POST", body: JSON.stringify({}) }),
  autotagRun: (payload) => request("/ai/autotag/run", { method: "POST", body: JSON.stringify(payload) }),
  autotagStatus: () => request("/ai/autotag/status"),
  autotagClear: () => request("/ai/autotag/clear", { method: "POST", body: JSON.stringify({}) }),
  wd14Preview: (image_id) => request("/ai/wd14/preview", { method: "POST", body: JSON.stringify({ image_id }) }),
  wd14Apply: (image_id, tags) => request("/ai/wd14/apply", { method: "POST", body: JSON.stringify({ image_id, tags }) }),
  wd14Batch: (ids) => request("/ai/wd14/batch", { method: "POST", body: JSON.stringify({ ids }) }),
  wd14PreviewBatch: (ids) => request("/ai/wd14/preview-batch", { method: "POST", body: JSON.stringify({ ids }) }),
  wd14ApplyBatch: (items) => request("/ai/wd14/apply-batch", { method: "POST", body: JSON.stringify({ items }) }),

  stats: () => request("/stats"),
  settings: () => request("/settings"),
  saveSettings: (payload) => request("/settings", { method: "PATCH", body: JSON.stringify(payload) }),
  cache: () => request("/cache"),
  clearCache: () => request("/cache/clear", { method: "POST" }),
  backups: () => request("/backups"),
  backupNow: () => request("/backup", { method: "POST" }),
  restoreBackup: (name) => request("/backup/restore", { method: "POST", body: JSON.stringify({ name }) }),
  tokens: () => request("/tokens"),
  createToken: (name) => request("/tokens", { method: "POST", body: JSON.stringify({ name }) }),
  deleteToken: (id) => request(`/tokens/${id}`, { method: "DELETE" }),
  reveal: (path, select = true) =>
    request("/system/reveal", { method: "POST", body: JSON.stringify({ path, select }) }),
};

export const thumbUrl = (id, size = 256) => `${API}/photos/${id}/thumb?size=${size}`;
export const fileUrl = (id) => `${API}/photos/${id}/file`;
export const recycleThumb = (id) => `${API}/recycle/${id}/thumb`;

export function downloadUrl(ids = [], albumId = null, name = "") {
  const sp = new URLSearchParams();
  if (albumId) sp.set("album_id", String(albumId));
  else if (ids.length) sp.set("ids", ids.join(","));
  if (name) sp.set("name", name);
  return `${API}/photos/download?${sp.toString()}`;
}
