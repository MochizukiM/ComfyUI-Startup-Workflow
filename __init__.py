"""
ComfyUI Startup Workflow
========================
在「完全空白的工作流」与「本地保存的工作流」中选择一个，作为 ComfyUI 启动时默认打开的工作流。

实现原理
--------
ComfyUI 后端自带 GET /default_workflow 路由，直接返回 ComfyUI 根目录下的
default_workflow.json；新版前端在启动时会预取它作为默认工作流
（设置 Comfy.Workflow.DefaultGraph = Default 时生效）。

本插件：
  1. 在设置菜单中提供选择（空白工作流 / 用户工作流），写入 ComfyUI 根目录的
     default_workflow.json；首次修改前自动备份原文件。
  2. 配置与期望工作流内容同时保存在 user/ 目录（ComfyUI 更新不会覆盖 user/）。
  3. 每次 ComfyUI 启动时自动检测 default_workflow.json 是否被更新覆盖，
     若不一致则立即刷回；请求配置时也会兜底校验。
  4. 配套前端扩展在启动时主动加载所选工作流，覆盖浏览器保存的上次会话状态，
     即使 default_workflow.json 被覆盖，前端仍按选择打开。
"""

import json
import logging
import os
import shutil

import folder_paths

try:
    from server import PromptServer

    _ROUTES = PromptServer.instance.routes
except Exception:  # 允许脱离 ComfyUI 环境单独导入核心逻辑做测试
    _ROUTES = None

from aiohttp import web

# ---------------------------------------------------------------------------
# 路径常量
# ---------------------------------------------------------------------------
PLUGIN_DIR = os.path.dirname(os.path.realpath(__file__))
COMFY_ROOT = getattr(folder_paths, "base_path", None) or os.path.dirname(
    os.path.dirname(PLUGIN_DIR)
)
DEFAULT_WORKFLOW_FILE = os.path.join(COMFY_ROOT, "default_workflow.json")
DEFAULT_WORKFLOW_BACKUP = DEFAULT_WORKFLOW_FILE + ".startup-workflow.bak"
USER_DIR = folder_paths.get_user_directory()
CONFIG_FILE = os.path.join(USER_DIR, "startup_workflow_config.json")
# 期望内容的缓存副本，随配置一起写在 user/ 下，ComfyUI 更新不会覆盖
CACHE_FILE = os.path.join(USER_DIR, "startup_workflow_cache.json")

LOGGER = logging.getLogger("ComfyUI-Startup-Workflow")
API_PREFIX = "/startup-workflow"

# 与新版前端 blankGraph 一致的完全空白工作流
BLANK_WORKFLOW = {
    "last_node_id": 0,
    "last_link_id": 0,
    "nodes": [],
    "links": [],
    "groups": [],
    "config": {},
    "extra": {},
    "version": 0.4,
}


# ---------------------------------------------------------------------------
# 核心逻辑
# ---------------------------------------------------------------------------
def _workflow_dirs():
    """返回用户数据目录下所有可能存放工作流的目录（兼容不同版本布局）。"""
    candidates = [os.path.join(USER_DIR, "workflows")]
    try:
        for entry in sorted(os.listdir(USER_DIR)):
            full = os.path.join(USER_DIR, entry)
            if os.path.isdir(full):
                candidates.append(os.path.join(full, "workflows"))
    except OSError:
        pass

    result = []
    seen = set()
    for path in candidates:
        norm = os.path.normpath(path)
        if norm not in seen and os.path.isdir(norm):
            seen.add(norm)
            result.append(norm)
    return result


def _picked_workflow_file():
    """本地导入的工作流放到用户工作流目录，保证能被 list_workflows 列出。"""
    dirs = _workflow_dirs()
    target_dir = dirs[0] if dirs else os.path.join(USER_DIR, "default", "workflows")
    os.makedirs(target_dir, exist_ok=True)
    return os.path.join(target_dir, "startup_workflow_picked.json")


def list_workflows():
    """列出 ComfyUI 中已保存的所有本地工作流，返回相对 USER_DIR 的路径。"""
    items = []
    user_base = os.path.normpath(USER_DIR)
    for wf_dir in _workflow_dirs():
        for root, _, files in os.walk(wf_dir):
            for filename in sorted(files):
                if filename.startswith(".") or not filename.lower().endswith(".json"):
                    continue
                full = os.path.join(root, filename)
                try:
                    stat = os.stat(full)
                    rel = os.path.relpath(full, user_base).replace("\\", "/")
                    items.append(
                        {
                            "path": rel,
                            "name": rel,
                            "size": stat.st_size,
                            "modified": stat.st_mtime,
                        }
                    )
                except OSError:
                    continue
    items.sort(key=lambda item: item["path"].lower())
    return items


def _resolve_user_path(rel_path):
    """安全地把相对路径解析到 USER_DIR 内，防止路径穿越。"""
    base = os.path.realpath(USER_DIR)
    target = os.path.realpath(os.path.join(base, rel_path))
    if target != base and not target.startswith(base + os.sep):
        raise ValueError("非法的工作流路径")
    return target


def load_config():
    """读取插件配置；未配置时 mode 为 None，不干预 ComfyUI 原有行为。"""
    cfg = {"mode": None, "workflow": None}
    if os.path.isfile(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                if data.get("mode") in ("blank", "workflow"):
                    cfg["mode"] = data["mode"]
                if isinstance(data.get("workflow"), str):
                    cfg["workflow"] = data["workflow"]
        except (OSError, ValueError):
            pass
    return cfg


def resolve_startup_graph(cfg):
    """根据配置解析出要作为默认打开的工作流 JSON，失败返回 (None, None)。"""
    if cfg.get("mode") != "workflow" or not cfg.get("workflow"):
        return BLANK_WORKFLOW, None
    try:
        path = _resolve_user_path(cfg["workflow"])
    except ValueError:
        return None, None
    if not os.path.isfile(path):
        return None, None
    try:
        with open(path, "r", encoding="utf-8") as f:
            graph = json.load(f)
    except (OSError, ValueError):
        return None, None
    if not isinstance(graph, dict) or not isinstance(graph.get("nodes"), list):
        return None, None
    return graph, cfg["workflow"]


def _write_graph(graph):
    """把工作流原子写入 default_workflow.json，首次改动前备份原文件。"""
    os.makedirs(USER_DIR, exist_ok=True)
    os.makedirs(COMFY_ROOT, exist_ok=True)

    # 首次改动前备份 ComfyUI 自带的 default_workflow.json
    if os.path.isfile(DEFAULT_WORKFLOW_FILE) and not os.path.isfile(
        DEFAULT_WORKFLOW_BACKUP
    ):
        try:
            shutil.copy2(DEFAULT_WORKFLOW_FILE, DEFAULT_WORKFLOW_BACKUP)
        except OSError:
            pass

    tmp_file = DEFAULT_WORKFLOW_FILE + ".tmp"
    with open(tmp_file, "w", encoding="utf-8") as f:
        json.dump(graph, f, ensure_ascii=False, indent=2)
    os.replace(tmp_file, DEFAULT_WORKFLOW_FILE)


def get_expected_graph(cfg):
    """获取期望的启动工作流；若所选文件丢失则回退到 user/ 下的缓存副本。"""
    graph, _ = resolve_startup_graph(cfg)
    if graph is not None:
        return graph
    if os.path.isfile(CACHE_FILE):
        try:
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                cached = json.load(f)
            if isinstance(cached, dict) and isinstance(cached.get("nodes"), list):
                return cached
        except (OSError, ValueError):
            pass
    return None


def _graphs_equal(a, b):
    """忽略键顺序与空白差异比较两份工作流 JSON。"""
    try:
        return json.dumps(a, sort_keys=True, ensure_ascii=False) == json.dumps(
            b, sort_keys=True, ensure_ascii=False
        )
    except (TypeError, ValueError):
        return False


def sync_default_workflow():
    """检测 default_workflow.json 是否被更新覆盖，若与配置不一致则自动刷回。

    在 ComfyUI 启动时（custom_nodes 导入阶段）以及每次读取配置时调用，
    确保 ComfyUI 更新覆盖文件后能立即恢复。返回是否发生了刷写。
    """
    cfg = load_config()
    if cfg.get("mode") is None:
        return False
    expected = get_expected_graph(cfg)
    if expected is None:
        return False

    current = None
    if os.path.isfile(DEFAULT_WORKFLOW_FILE):
        try:
            with open(DEFAULT_WORKFLOW_FILE, "r", encoding="utf-8") as f:
                current = json.load(f)
        except (OSError, ValueError):
            current = None

    if _graphs_equal(current, expected):
        return False

    _write_graph(expected)
    LOGGER.info(
        "检测到 default_workflow.json 与配置不一致（可能被 ComfyUI 更新覆盖），已自动刷回"
    )
    return True


def apply_config(cfg):
    """保存配置、缓存期望内容，并写入 default_workflow.json。"""
    graph, _ = resolve_startup_graph(cfg)
    if graph is None:
        raise ValueError("无法读取所选工作流，请重新选择")

    _write_graph(graph)

    os.makedirs(USER_DIR, exist_ok=True)
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    with open(CACHE_FILE, "w", encoding="utf-8") as f:
        json.dump(graph, f, ensure_ascii=False, indent=2)


def get_status():
    """供前端启动时读取的完整状态；顺带兜底刷回被覆盖的文件。"""
    restored = sync_default_workflow()
    cfg = load_config()
    graph = get_expected_graph(cfg)
    return {
        "mode": cfg["mode"],
        "workflow": cfg["workflow"],
        "graph": graph,
        "valid": graph is not None,
        "workflows": list_workflows(),
        "default_workflow_file": DEFAULT_WORKFLOW_FILE,
        "backup_created": os.path.isfile(DEFAULT_WORKFLOW_BACKUP),
        "restored": restored,
    }


# ---------------------------------------------------------------------------
# HTTP API
# ---------------------------------------------------------------------------
if _ROUTES is not None:

    @_ROUTES.get(API_PREFIX + "/config")
    async def get_startup_workflow_config(request):
        return web.json_response(get_status())

    @_ROUTES.get(API_PREFIX + "/workflows")
    async def get_saved_workflows(request):
        return web.json_response({"workflows": list_workflows()})

    @_ROUTES.post(API_PREFIX + "/config")
    async def set_startup_workflow_config(request):
        try:
            body = await request.json()
        except Exception:
            return web.json_response({"error": "请求体不是合法 JSON"}, status=400)

        mode = body.get("mode")
        if mode not in ("blank", "workflow"):
            return web.json_response(
                {"error": "mode 必须是 blank 或 workflow"}, status=400
            )

        cfg = {"mode": mode, "workflow": None}
        if mode == "workflow":
            content = body.get("content")
            if isinstance(content, dict) and isinstance(content.get("nodes"), list):
                # 用户从本地磁盘直接导入了一个 JSON 文件
                picked = _picked_workflow_file()
                with open(picked, "w", encoding="utf-8") as f:
                    json.dump(content, f, ensure_ascii=False, indent=2)
                cfg["workflow"] = os.path.relpath(picked, USER_DIR).replace("\\", "/")
            else:
                workflow = body.get("workflow")
                if not isinstance(workflow, str) or not workflow:
                    return web.json_response({"error": "请选择一个工作流"}, status=400)
                try:
                    path = _resolve_user_path(workflow)
                except ValueError:
                    return web.json_response({"error": "非法的工作流路径"}, status=400)
                if not os.path.isfile(path):
                    return web.json_response(
                        {"error": "工作流文件不存在: " + workflow}, status=404
                    )
                cfg["workflow"] = workflow

        try:
            apply_config(cfg)
        except Exception as exc:
            return web.json_response({"error": str(exc)}, status=500)

        status = get_status()
        status["message"] = "已保存，重启或刷新 ComfyUI 后将默认打开所选工作流"
        return web.json_response(status)


# ComfyUI 每次启动（含更新后首次启动）都会导入 custom_nodes，
# 此时在前端请求 /default_workflow 之前自动检测并刷回被覆盖的文件。
try:
    sync_default_workflow()
except Exception as exc:
    LOGGER.warning("启动时刷回默认工作流失败: %s", exc)


NODE_CLASS_MAPPINGS = {}
NODE_DISPLAY_NAME_MAPPINGS = {}
WEB_DIRECTORY = "./web"

__all__ = [
    "NODE_CLASS_MAPPINGS",
    "NODE_DISPLAY_NAME_MAPPINGS",
    "WEB_DIRECTORY",
]
