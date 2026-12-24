# ComfyUI Startup Workflow

让 ComfyUI 启动时默认打开**空白工作流**或**用户保存的工作流**，并能在 ComfyUI 更新覆盖默认工作流后自动刷回，无需每次重新设置。

## 功能

- 在 ComfyUI **设置菜单**中选择启动默认工作流：
  - **空白工作流**：启动时打开一张没有任何节点的空白画布
  - **用户工作流**：从已保存的工作流中选择，也可导入本地任意 `.json` 工作流文件
- 选择后重启或刷新页面即可默认打开所选工作流（由 ComfyUI 依据 `default_workflow.json` 原生加载，不额外新建标签页）
- **防更新覆盖**：ComfyUI 更新会重置根目录的 `default_workflow.json`，本插件会在每次启动时自动检测并刷回你选择的默认工作流
- 纯前端 + 轻量后端 API，无需额外 Python 依赖

## 安装

把整个文件夹放到 ComfyUI 的 `custom_nodes` 目录下，重启 ComfyUI：

```
ComfyUI/
└── custom_nodes/
    └── ComfyUI-Startup-Workflow/
        ├── __init__.py
        ├── README.md
        └── web/
            └── extension.js
```

ComfyUI 桌面版的实际路径通常为 `D:\ComfyUI\ComfyUI\custom_nodes\`（即包含 `main.py`、`server.py` 的那一层目录下的 `custom_nodes`）。

## 使用

1. 启动 ComfyUI，打开 **设置（Settings）**
2. 找到分类 **「启动默认工作流」** → 设置项 **「启动默认工作流」**
3. 在下拉框中选择：
   - **空白工作流**：直接生效
   - **用户工作流**：从下拉列表选择已保存的工作流（显示文件名），或点 **「导入 JSON」** 选择本地工作流文件
4. 重启或刷新 ComfyUI 后即默认打开所选工作流

## 实现原理

ComfyUI 后端自带 `GET /default_workflow` 路由，返回根目录下的 `default_workflow.json`；前端启动时会预取它作为默认工作流。本插件在此基础上做了多层保障：

1. **配置保存在 `user/` 目录**：配置与期望工作流内容缓存于 `user/startup_workflow_config.json`、`user/startup_workflow_cache.json`，ComfyUI 更新不会覆盖 `user/`。
2. **启动自动刷回**：ComfyUI 启动时先导入 `custom_nodes`，之后才注册路由并等待浏览器请求 `/default_workflow`。插件在导入阶段即对比 `default_workflow.json` 与期望内容，不一致则立即原子写回；读取配置时也会兜底校验。
3. **不重复新建标签页**：前端扩展不在启动时调用 `loadGraphData`，启动工作流完全由 ComfyUI 依据 `default_workflow.json` 原生加载，避免重复打开起始工作流标签页。
4. **首次修改前自动备份**：原文件备份为 `default_workflow.json.startup-workflow.bak`。

### 提供的 API

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/startup-workflow/config` | 获取当前配置、期望工作流和已保存工作流列表（含兜底刷回） |
| `GET` | `/startup-workflow/workflows` | 列出 `user/` 下已保存的工作流 |
| `POST` | `/startup-workflow/config` | 保存选择（`{"mode":"blank"}` 或 `{"mode":"workflow","workflow":"..."}` / `{"mode":"workflow","content":{...}}`） |

### 相关文件

- `ComfyUI/default_workflow.json`：ComfyUI 实际读取的默认工作流文件（由插件维护）
- `ComfyUI/default_workflow.json.startup-workflow.bak`：首次修改前的原文件备份
- `user/startup_workflow_config.json`：插件配置（mode + 工作流路径）
- `user/startup_workflow_cache.json`：期望工作流内容缓存
- `user/default/workflows/startup_workflow_picked.json`：通过「导入 JSON」导入的工作流

## 卸载 / 恢复默认

1. 删除 `custom_nodes/ComfyUI-Startup-Workflow` 文件夹
2. 将 `default_workflow.json.startup-workflow.bak` 覆盖回 `default_workflow.json`
3. 删除 `user/startup_workflow_config.json` 和 `user/startup_workflow_cache.json`
4. 重启 ComfyUI

## 兼容性

- 支持 ComfyUI 源码版与桌面版（Windows / Linux / macOS）
- 通过 `app.ui.settings.addSetting` 挂入设置菜单，兼容新旧版 ComfyUI 前端

## 许可证

MIT
