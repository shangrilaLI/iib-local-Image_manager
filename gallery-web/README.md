# gallery-web（Vue 版前端）

图库的新前端，Vue 3 + Vite，按 `原型/index.html` 还原视觉，调用 `/api/v1`。

## 开发

```bash
npm install
npm run dev          # http://127.0.0.1:5173 ，/api 代理到 8000
```

## 构建与部署

```bash
npm run build        # 产物在 dist/
```

主服务启动时会自动把 `dist/` 挂到 `/vue/`（`app.py::_mount_gallery`）。
访问 <http://127.0.0.1:8000/vue/>。

## 结构

```
src/
  api.js                 所有 /api/v1 接口
  store.js               全局状态、标签页、对话框、右键菜单、提示
  utils.js               格式化与常量
  styles.css             原型样式 + 应用级补充
  composables/
    photoActions.js      照片操作（收藏/评分/标签/右键菜单）
    albumActions.js      相册操作与右键菜单
  components/
    Sidebar / TopBar / ViewTabs / BatchBar
    PhotoCard / AlbumCard / Immersive
    DialogHost / ContextMenu / ToastHost / RuleEditor
  views/
    GalleryView / TimelineView / AlbumView / FoldersView
    TagsView / DupesView / RecycleView / StatsView / SettingsView
```

## 约定

- 状态改动直接改 `state`（reactive），界面自动更新，不再手写刷新
- 所有写操作走 `api.*`，失败用 `toast()` 提示
- 不用浏览器原生 `prompt/confirm`，统一用 `uiPrompt/uiConfirm/uiChoose/uiForm/uiTagPicker`
