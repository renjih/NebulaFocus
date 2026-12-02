# NebulaFocus — 3D 银河星域桌面注意力挂件

> 把手头所有项目与待办，变成桌面上可 360° 拖拽旋转的 3D 星云星轨。  
> **纯本地运行 · 零云端依赖 · 零 API Key · 开箱即用（MIT 开源）**

![NebulaFocus 截图](docs/screenshot.jpg)

[English](#english) · 中文

---

## 核心特性

- **实时 WebGL 3D 星云与引力轨道**：原生 WebGL GLSL 流体星云着色器 + 3D 星团轨道，按「卡手程度 / 近期排期 / 项目体量」实时计算综合引力，高优先级星体自动靠近星核。
- **三维引力权重滑条 & 时间切片**：拖动滑条即时重排星轨，一键按 `2H / 4H / 6H` 专注预算自动分配每个任务的建议分钟数。
- **Windows 透明无边框桌面悬浮窗**：基于 `pywebview`（WebView2 硬件加速），支持全局热键一键切换**鼠标穿透 / 置顶或贴桌面底层 / 透明度微调**；无 Python 环境时自动降级为 Edge `--app` 无框窗口。
- **双模式纯本地持久化**：
  - **桌面服务模式**（`start_nebula.bat` / `server.py`）：所有新建、编辑、删除与快速调谐实时写入本地 `projects.json`。
  - **零安装单文件模式**（直接双击 `nebula_focus.html`）：macOS / Linux / Windows 浏览器直接打开即用，修改保存在浏览器 `localStorage`，支持右上角一键**导出 / 导入 `projects.json`**。

---

## 30 秒快速开始

### 方式 A：Windows 桌面透明悬浮窗（推荐）

1. 下载并解压本仓库（或 `git clone`）。
2. 双击 **`start_nebula.bat`** 即可启动：
   - 若本机已安装 Python 3.10+，脚本会自动安装 `pywebview` 并拉起本地服务与透明悬浮窗。
   - 若未安装 Python，脚本会自动回退为 PowerShell + Edge 无边框悬浮窗。

### 方式 B：命令行手动启动（Windows / macOS / Linux）

```bash
pip install pywebview   # 可选，仅桌面透明悬浮窗需要
python server.py --port 8765
```

然后在浏览器打开 `http://127.0.0.1:8765/`，或在 Windows 下运行：

```bash
pythonw desktop_overlay_win.pyw --width 1100 --height 680
```

### 方式 C：零安装直接打开

直接用 Chrome / Edge / Safari 双击打开 **`nebula_focus.html`** 即可体验完整 3D 星云、增删改任务与 JSON 导入导出。

---

## Windows 悬浮窗全局快捷键

| 快捷键 | 功能 |
| --- | --- |
| `Ctrl + Alt + T` | 切换**鼠标穿透**（开启后不挡背后窗口点击，再按恢复交互） |
| `Ctrl + Alt + O` | 切换**窗口置顶** / **贴附桌面底层** |
| `Ctrl + Alt + ↑` | 提高窗口不透明度（+10%） |
| `Ctrl + Alt + ↓` | 降低窗口不透明度（-10%，最低 35%） |
| `Ctrl + Alt + Q` | 退出悬浮窗（同时关掉后台本地服务） |

> 若主快捷键被其他软件占用，程序会自动尝试注册 `Ctrl + Shift + Alt + 对应键`。  
> 没装 Python 时的备用模式（Edge 无边框窗口）没有这些快捷键，直接关窗口即可，后台服务会随之自动停止。  
> 拖动顶部边缘或点击右上角 `⠿ 移窗` 可自由移动窗口；拖动右下角 `◢` 或边缘可自由缩放。

---

## 安全说明

本地服务只监听 `127.0.0.1`，并且只接受 NebulaFocus 自己界面发来的请求：其他网站发起的跨站请求、DNS 重绑定请求都会被拒绝（403），不能读取、清空或替换你的任务数据。

---

## 数据结构（`projects.json`）

首次运行会自动生成内置 5 星团 / 15 项示例数据的 `projects.json`（仓库本身不带这个文件，且已写进 `.gitignore`——你自己的真实任务只存在本机，不会被误提交）。桌面服务模式还会把你的数据渲染成 `nebula_focus.local.html` 供离线回退使用，同样被忽略；仓库里的 `nebula_focus.html` 永远只是示例。你可以直接在界面点击 **`＋ 新建`** / **`编辑`** 管理，也可以用任意编辑器直接修改 `projects.json` 后点右上角 **`重载`**：

```json
{
  "schema_version": "1.0.0",
  "clusters": [
    {
      "id": "game",
      "name": "独立游戏星团",
      "en_name": "INDIE GAME NEBULA",
      "color": "#f4b860",
      "accent": "#ffd996",
      "orbit_angle_deg": 18.0,
      "orbit_radius": 255.0,
      "orbit_y": 24.0,
      "description": "独立游戏原型、像素美术与关卡打磨"
    }
  ],
  "projects": [
    {
      "id": "item-01",
      "name": "像素咖啡馆模拟 · Pixel Cafe",
      "cluster_id": "game",
      "schedule_tier": "P0",
      "blocker_score": 78,
      "recency_heat": 94,
      "size_score": 88,
      "stage": "核心联调中",
      "topic": "昼夜光影与客人点单对话系统联调",
      "blocker_reason": "2 个动画状态机边界待收口",
      "tag": "Godot / GDScript",
      "note": "",
      "is_active": true
    }
  ]
}
```

---

## 目录结构

```text
NebulaFocus/
├── start_nebula.bat        # Windows 一键启动脚本
├── launch_hud.ps1          # 无 Python 环境回退启动器
├── server.py               # 零第三方依赖本地 HTTP 服务 (127.0.0.1:8765)
├── local_store.py          # 本地 JSON 读写与三维引力评分引擎
├── desktop_overlay_win.pyw # Windows 透明无边框悬浮窗 + Win32 全局热键
├── ui_template.html        # WebGL 3D 星云前端模板
├── nebula_focus.html       # 预渲染独立单文件版（双击即开）
├── docs/screenshot.jpg     # README 截图
├── test_local_store.py     # 单元测试与隐私脱敏校验
├── requirements.txt        # 可选依赖 (pywebview)
└── LICENSE                 # MIT License
```

> `projects.json` 首次运行时自动生成，不在仓库内。

---

## License

[MIT License](./LICENSE) — 自由使用、修改与二次创作。

---

## English

**NebulaFocus** turns your projects and to-dos into a 3D star-cluster you can drag and rotate on your desktop. Items that are more blocked, more urgent or bigger get pulled closer to the core, and the side panel splits a 2H / 4H / 6H focus budget into suggested minutes per task.

- 100% local: no cloud, no account, no API key. Data lives in a local `projects.json` (auto-created with sample data on first run, git-ignored).
- **Windows desktop overlay**: double-click `start_nebula.bat` (Python 3.10+ optional — falls back to an Edge `--app` window). Hotkeys: `Ctrl+Alt+T` click-through, `Ctrl+Alt+O` on-top / desktop layer, `Ctrl+Alt+↑/↓` opacity, `Ctrl+Alt+Q` quit (also stops the background server).
- **Any OS, any browser**: `python server.py --port 8765` then open `http://127.0.0.1:8765/`, or just double-click `nebula_focus.html` (stores edits in `localStorage`, with JSON import/export).
- Your data never touches tracked files: `projects.json` and the runtime `nebula_focus.local.html` are git-ignored; the shipped `nebula_focus.html` is sample data only.
- The local server only answers its own UI on `127.0.0.1`: cross-site and DNS-rebinding requests are rejected, so other websites can't read or wipe your tasks.
- Tests: `python -m unittest discover -v`

UI text is currently Chinese. MIT licensed — PRs welcome.
