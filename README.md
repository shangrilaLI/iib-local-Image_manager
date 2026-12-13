# 本地图库（iib-local-Image_manager）

本地优先的图片管理器：在**不导入、不移动原文件**的前提下，为已有图片目录建立索引，提供浏览、相册、标签、搜索、去重、回收站与自动标签。
<img width="2457" height="1360" alt="image" src="https://github.com/user-attachments/assets/73846af7-e260-4819-b1cf-ed0f5cf8af2f" />


基于 [zanllp/infinite-image-browsing](https://github.com/zanllp/infinite-image-browsing)（MIT）改造，保留上游内部 ID 与 API 结构，新增本地图库模块与 Vue 3 前端。

- 本地前端：`http://127.0.0.1:8000/vue/`
- 上游界面：`http://127.0.0.1:8000/`
- API 前缀：`/api/v1`

---

## 功能

### 浏览

- 时间线 / 网格 / 瀑布流三种布局，可分别记忆排序（拍摄时间 / 加入时间 / 手动顺序）
- 多标签页、侧栏折叠、浅色 / 深色主题
- 详情页：左图右信息、EXIF、所属相册、标签、评分、收藏
- 沉浸模式（抖音式全屏竖向翻页）：滚轮/滑动/↑↓/空格翻页，`Esc` 退出
- 文件夹视图：目录树、面包屑、文件夹右键菜单、图片分页（200/页，可加载更多）

### 相册

- 手动相册 + 智能相册，支持子相册（最多 5 层）
- 封面、描述、颜色、图标；拖拽调整手动顺序
- 相册间移动图片、移出当前相册
- 相册导出到文件夹、打包下载
- 相册内折叠重复图

### 标签与评分

- 手动标签、AI 标签、系统标签分组管理
- 标签颜色按名称哈希生成，可选 20 色调色板
- 批量打标签、删除标签（占用中可强制解除）
- 收藏、0–5 星评分

### 搜索与筛选

- 文件名 / 相册名 / 标签 / 设备，支持拼音
- 按目录、来源、格式、设备、标签、相册、日期、星级、收藏、比例、大小、主色筛选
- 相似图、重复图（像素哈希）
- 搜索历史、联想

### 扫描与索引

- 登记根目录，不复制、不移动文件
- 增量扫描：统计 → 建索引 → 清理失效 → 补元数据
- 支持暂停 / 继续、扫描进度、定时扫描、文件系统监听
- 新增根目录只扫描该目录
- 异常 mtime、损坏 EXIF、单个坏文件不会中断整次扫描

### 回收站

- 每个根目录独立 `.iib_recycle`
- 恢复时还原相册归属、标签、评分
- 支持彻底删除、清空

### 自动标签（可选）

- **M1 规则**：文件名、目录、EXIF 设备、尺寸、格式、视频时长、主色
- **M2 CLIP**：本地 ONNX，62 个中文标签
- **WD14**：本地 ONNX，9083 个 Danbooru 标签，单图勾选或批量共同标签确认
- 模型缺失时规则标签（M1）仍可用，CLIP/WD14 不可用；其余功能正常

### 设置

- 卡片样式：相册/文件夹 × 时间线/网格，分别配置信息、填充、边框、背景
- 顶栏「⚙ 视图设置」快速面板，与设置页同步
- 数据库位置（复制 `iib.db` 到新目录，写入 `.env`，重启生效）
- 缩略图档位、网格密度、时间线粒度
- 排除规则、监听、定时扫描、备份、缓存、API 令牌
- GPS 默认关闭

---

## 技术栈

| 层 | 技术 |
| --- | --- |
| 后端 | Python 3.12、FastAPI、Uvicorn、SQLite（FTS5、WAL） |
| 图像 | Pillow、pillow-heif、pillow-jxl-plugin、rawpy、PyAV |
| 自动标签 | onnxruntime 1.19.2、tokenizers |
| 前端 | Vue 3、Vite 5、原生 CSS 变量主题 |
| 桌面启动 | Windows `.bat`（uv 环境 + 浏览器） |

---

## 环境要求

- Windows 10 / 11（主要验证平台）
- Python **3.12**
- 可选：[uv](https://docs.astral.sh/uv/)（推荐，`setup.bat` 会自动安装）
- 可选：Node.js 18+（仅修改前端时需要）

> onnxruntime 固定 `1.19.2`，不要升级到 1.32：部分 Windows 机器导入会崩溃。

---

## 快速开始

### 方式一：一键脚本（推荐）

```bat
:: 1. 建环境并安装依赖
setup.bat

:: 2. 启动
start.bat
```

`setup.bat` 会：

1. 检查/安装 uv
2. 用 uv 安装 Python 3.12
3. 创建 `infinite-image-browsing\.venv`
4. 安装 `requirements.txt`
5. 校验关键依赖导入

`start.bat` 会：

- 优先使用 `.venv\Scripts\python.exe`
- 8000 端口被占用时直接打开页面
- 缺少前端 `dist` 时自动 `npm run build`
- 延迟打开 `http://127.0.0.1:8000/vue/`

### 方式二：手动

```bat
cd infinite-image-browsing
py -3.12 -m venv .venv
.venv\Scripts\activate
python -m pip install --upgrade pip
pip install -r requirements.txt
python app.py --port 8000
```

浏览器打开：

```
http://127.0.0.1:8000/vue/
```

### 前端二次开发

仓库已包含构建好的 `gallery-web/dist`，直接运行不需要 Node。修改前端后：

```bat
cd gallery-web
npm install
npm run build
```

---

## 模型（可选）

模型体积较大，**没有纳入 Git 仓库**。需要自动标签时，把模型放到：

```text
infinite-image-browsing/
└─ models/
   ├─ clip-vit-base-patch32/
   │  ├─ config.json
   │  ├─ preprocessor_config.json
   │  ├─ text_embeddings.npz
   │  ├─ tokenizer.json
   │  └─ onnx/
   │     ├─ vision_model_quantized.onnx
   │     └─ text_model_quantized.onnx
   └─ wd14-moat/
      ├─ model.onnx
      └─ selected_tags.csv
```

- CLIP 目录约 **149 MB**
- WD14 目录约 **311 MB**
- 缺失时：扫描、浏览、相册、标签、搜索、回收站均正常；规则标签可用，CLIP/WD14 不可用
- 不要用普通 Git 提交这些文件（单文件超过 GitHub 100 MB 限制）；用 Release 附件、网盘或 Git LFS 分发

进入「设置 → AI 功能」可配置 WD14 作用目录、阈值、最多标签数。

---

## 项目结构

```text
iib-local-Image_manager/
├─ start.bat / setup.bat              一键启动 / 环境安装
├─ README.md
├─ docs/
│  ├─ 需求和设计文档.md
│  ├─ 笔记-代码结构.md
│  └─ 审计报告.md
├─ infinite-image-browsing/
│  ├─ app.py                           FastAPI 入口
│  ├─ requirements.txt
│  ├─ iib.db                           本地数据库（Git 忽略）
│  ├─ models/                          自动标签模型（Git 忽略）
│  ├─ scripts/iib/gallery/             图库模块
│  │  ├─ api.py                        /api/v1 路由
│  │  ├─ service.py                    照片/相册/标签/统计查询
│  │  ├─ store.py                      回收站、移动、重命名
│  │  ├─ scanner.py                    扫描器
│  │  ├─ meta.py                       EXIF/尺寸/主色/拼音
│  │  ├─ autotag.py                    规则/CLIP/WD14
│  │  ├─ schema.py                     SQLite 迁移
│  │  └─ formats.py                    格式支持与安全时间
│  ├─ scripts/iib/db/datamodel.py      SQLite 连接、WAL、schema
│  └─ vue/                             上游界面
├─ gallery-web/                        Vue 3 本地前端
│  ├─ src/
│  └─ dist/                            已构建产物（Git 跟踪）
├─ 原型/                               交互原型
└─ 二次元/ samples/ demo-library/      示例图片（Git 忽略）
```

---

## 配置

### 数据库位置

默认：

```text
infinite-image-browsing/iib.db
```

可通过两种方式修改：

1. 界面：设置 → 图库与扫描 → 数据库位置 → 更改（复制当前库并写入 `.env`，重启生效）
2. 环境变量：

```bat
set IIB_DB_PATH=D:\data\iib.db
```

`.env` 示例见 `infinite-image-browsing/.env.example`。

### 根目录

设置 → 图库与扫描 → 添加根目录。

- 只登记路径，不移动文件
- 可添加多个根目录，单独停用/移除
- 每个根目录的回收站是 `<root>\.iib_recycle`

### 端口 / 监听地址

```bat
python app.py --port 8000 --host 127.0.0.1
```

默认只监听本机。对外网开放前请配置反代/访问令牌，并确认风险。

### 日志

- 默认写 `infinite-image-browsing/log.log`
- 打不开时自动退回 `%TEMP%\iib-gallery.log`
- 可用 `IIB_LOG_PATH` 指定路径

---

## API 概览

所有接口在 `/api/v1` 下，完整定义见 `http://127.0.0.1:8000/docs`。

| 模块 | 主要接口 |
| --- | --- |
| 照片 | `GET /photos`、`GET /photos/{id}`、`GET /photos/{id}/thumb`、`GET /photos/{id}/file`、`POST /photos/batch` |
| 搜索 | `GET /search`、`GET /photos/{id}/duplicates`、`GET /photos/{id}/similar`、`GET /similar/groups`、`POST /search/similar` |
| 相册 | `GET/POST /albums`、`GET/POST/DELETE /albums/{id}/photos`、`POST /albums/{id}/order` |
| 标签 | `GET/POST /tags`、`PATCH/DELETE /tags/{name}`、批量打标签用 `POST /photos/batch` |
| 扫描 | `POST /library/scan`、`GET /library/scan/status`、`POST /library/scan/pause|resume|cancel` |
| 根目录 | `GET/POST/PATCH/DELETE /library/roots`、`POST /library/roots/pick-folder` |
| 回收站 | `GET /recycle`、`POST /recycle/restore`、`POST /recycle/purge` |
| 设置 | `GET/PATCH /settings`、`GET/POST /library/db-path` |
| 自动标签 | `POST /ai/autotag/run`、`POST /ai/wd14/preview|apply|preview-batch|apply-batch` |

---

## 测试

```bat
cd infinite-image-browsing
.venv\Scripts\python.exe -m pytest tests/unit/test_gallery.py -q
```

当前结果：

```text
5 passed
```

---

## 已知限制

- **图片 ID 不稳定**：重建索引、回收恢复、删除后重新扫描都会产生新 ID；旧标签页缓存的 ID 可能失效，界面会提示刷新
- 扫描是单线程后台任务，超大图库的元数据阶段仍会占用 CPU；不会再把前端读请求锁死（WAL + 分批提交）
- 缩略图按需生成，扫描阶段不预生成
- 重命名不会同步旧缩略图缓存与 FTS 名称（后续可补）
- 移动到文件夹不会校验目标是否在已登记根目录内
- 默认无鉴权，适合本机/局域网可信环境
- 文件夹选择器由后端进程弹出，要求后端运行在有桌面的 Windows 会话中
- 示例图片、模型、`iib.db` 不在仓库中，clone 后是空库

---

## 数据与隐私

- 图片始终留在原目录，应用只写自己的数据库、缩略图缓存与 `.iib_recycle`
- GPS 默认不读取，可在设置中开启
- 不依赖云端；自动标签全部本地推理
- 备份、API 令牌、远程访问按需开启

---

## 更多文档

- [需求与设计文档](docs/需求和设计文档.md)
- [代码结构笔记](docs/笔记-代码结构.md)
- [审计与修复记录](docs/审计报告.md)

---

## 许可与致谢

- 本项目基于 [zanllp/infinite-image-browsing](https://github.com/zanllp/infinite-image-browsing)，上游代码为 MIT License，许可证见 `infinite-image-browsing/LICENSE`
- CLIP / WD14 模型版权归各自发布者所有，模型不随仓库分发

---

## 常见问题

**启动时报 `[Errno 10048]` / 端口被占用**

8000 已被其他进程占用。关掉旧服务，或：

```bat
python app.py --port 8001
```

**`database is locked`**

确认只运行了一个后端实例；本项目已启用 WAL 与单次 schema 初始化。若仍出现，检查 `iib.db` 是否放在网络盘/移动盘，建议放本地 NTFS。

**添加了目录但图片不显示**

- 根目录是否被「停用」
- 是否执行过「立即扫描」
- 扫描进度里是否有 `error`
- 目录是否命中了排除规则

**自动标签不可用**

- `models/clip-vit-base-patch32`、`models/wd14-moat` 是否存在且完整
- onnxruntime 是否为 1.19.2
- 查看「设置 → AI 功能」的状态文字

**换机器后相册/标签对不上**

`iib.db` 里保存的是绝对路径和图片 ID；换机器后需要重新登记根目录并扫描。建议迁移前备份 `iib.db`。

**文件夹选择框没弹出**

后端需要运行在有桌面的 Windows 会话中；服务/无桌面环境会自动退回手动输入路径。
