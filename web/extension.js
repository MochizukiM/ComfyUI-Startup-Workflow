import { app } from "../../scripts/app.js";

const API_BASE = "/startup-workflow";
const TOAST_ID = "startup-workflow-toast";
const SETTING_ID = "StartupWorkflow.DefaultWorkflow";
const CATEGORY = ["启动默认工作流"];

async function apiGet(path) {
  const res = await fetch(API_BASE + path, { cache: "no-store" });
  if (!res.ok) throw new Error("HTTP " + res.status);
  return res.json();
}

async function apiPost(path, data) {
  const res = await fetch(API_BASE + path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  const json = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(json.error || "HTTP " + res.status);
  return json;
}

function shortName(path) {
  const parts = String(path || "").split("/");
  if (parts.length >= 3 && parts[0] === "default" && parts[1] === "workflows") {
    return parts.slice(2).join("/");
  }
  return String(path || "");
}

function encodeValue(mode, workflow) {
  if (mode === "workflow" && workflow) return "workflow:" + workflow;
  return "blank";
}

function decodeValue(value) {
  if (typeof value === "string" && value.startsWith("workflow:")) {
    return { mode: "workflow", workflow: value.slice("workflow:".length) };
  }
  return { mode: "blank", workflow: null };
}

function showToast(message, isError = false) {
  let toast = document.getElementById(TOAST_ID);
  if (!toast) {
    toast = document.createElement("div");
    toast.id = TOAST_ID;
    Object.assign(toast.style, {
      position: "fixed",
      right: "20px",
      bottom: "20px",
      zIndex: "100000",
      padding: "10px 16px",
      borderRadius: "8px",
      fontFamily: "system-ui, sans-serif",
      fontSize: "13px",
      boxShadow: "0 4px 18px rgba(0,0,0,0.35)",
      maxWidth: "380px",
      transition: "opacity 0.25s",
    });
    document.body.appendChild(toast);
  }
  toast.textContent = message;
  toast.style.background = isError ? "#b42318" : "#1f883d";
  toast.style.color = "#fff";
  toast.style.opacity = "1";
  clearTimeout(toast._timer);
  toast._timer = setTimeout(() => {
    toast.style.opacity = "0";
    setTimeout(() => toast.remove(), 300);
  }, 3500);
}

async function waitForGraphReady(timeoutMs = 6000) {
  const start = Date.now();
  while (Date.now() - start < timeoutMs) {
    if (app.rootGraph && app.canvas && app.isGraphReady !== false) return true;
    await new Promise((resolve) => setTimeout(resolve, 60));
  }
  return false;
}

async function loadStartupGraph(graph, workflowName) {
  if (!graph) return false;
  const ready = await waitForGraphReady();
  if (!ready) {
    console.warn("[StartupWorkflow] graph was not ready in time");
    return false;
  }
  // 清理旧版 ComfyUI 保存在 localStorage 的上次工作流，避免覆盖启动工作流
  try {
    localStorage.removeItem("ComfyUI:Workflow");
  } catch (e) {
    // 忽略隐私模式下的存储异常
  }
  try {
    await app.loadGraphData(graph, true, true, workflowName || null);
    return true;
  } catch (e) {
    console.error("[StartupWorkflow] failed to load startup graph", e);
    return false;
  }
}

function makeButton(label, onClick) {
  const btn = document.createElement("button");
  btn.type = "button";
  btn.textContent = label;
  Object.assign(btn.style, {
    padding: "5px 10px",
    borderRadius: "5px",
    border: "1px solid var(--border-color, #4e4e4e)",
    background: "var(--comfy-input-bg, #2b2b2b)",
    color: "var(--input-text, #ececf1)",
    fontSize: "12px",
    cursor: "pointer",
    whiteSpace: "nowrap",
  });
  btn.addEventListener("click", onClick);
  return btn;
}

/**
 * ComfyUI 设置面板自定义控件：type 为函数时，
 * ComfyUI 调用 (name, setter, value, attrs) 并把返回元素渲染到设置项右侧。
 */
function renderStartupWorkflowSetting(_name, setter, value) {
  const root = document.createElement("div");
  root.style.cssText =
    "display:flex;flex-wrap:wrap;align-items:center;gap:8px;font-size:12px;max-width:100%;";

  const selectStyle =
    "padding:5px 8px;border-radius:5px;border:1px solid var(--border-color,#4e4e4e);" +
    "background:var(--comfy-input-bg,#2b2b2b);color:var(--input-text,#ececf1);" +
    "font-size:12px;max-width:220px;";

  const modeSelect = document.createElement("select");
  modeSelect.style.cssText = selectStyle;
  modeSelect.append(
    new Option("空白工作流", "blank"),
    new Option("用户工作流", "workflow")
  );
  modeSelect.value = decodeValue(value).mode;

  const wfSelect = document.createElement("select");
  wfSelect.style.cssText = selectStyle;

  const fileInput = document.createElement("input");
  fileInput.type = "file";
  fileInput.accept = ".json,application/json";
  fileInput.style.display = "none";

  const importBtn = makeButton("导入 JSON", () => fileInput.click());
  const status = document.createElement("span");
  status.style.cssText = "font-size:11px;opacity:.7;color:var(--input-text,#ccc);";

  function syncVisibility() {
    const isWorkflow = modeSelect.value === "workflow";
    wfSelect.style.display = isWorkflow ? "" : "none";
    importBtn.style.display = isWorkflow ? "" : "none";
  }

  function refreshWorkflows(workflows, selectedPath) {
    wfSelect.innerHTML = "";
    if (!workflows.length) {
      wfSelect.append(new Option("（暂无用户工作流）", ""));
      return;
    }
    for (const w of workflows) {
      wfSelect.append(new Option(shortName(w.path), w.path));
    }
    if (selectedPath && workflows.some((w) => w.path === selectedPath)) {
      wfSelect.value = selectedPath;
    }
  }

  function commit() {
    const mode = modeSelect.value;
    const workflow = mode === "workflow" ? wfSelect.value : null;
    if (mode === "workflow" && !workflow) {
      status.textContent = "请先选择一个用户工作流";
      return;
    }
    status.textContent = "已选择";
    setter(encodeValue(mode, workflow));
  }

  modeSelect.addEventListener("change", () => {
    syncVisibility();
    commit();
  });
  wfSelect.addEventListener("change", commit);

  fileInput.addEventListener("change", async () => {
    const file = fileInput.files && fileInput.files[0];
    if (!file) return;
    status.textContent = "导入中…";
    try {
      const content = JSON.parse(await file.text());
      if (!content || !Array.isArray(content.nodes)) {
        throw new Error("不是有效的工作流 JSON");
      }
      await apiPost("/config", { mode: "workflow", content });
      const cfg = await apiGet("/config");
      refreshWorkflows(cfg.workflows || [], cfg.workflow);
      modeSelect.value = "workflow";
      syncVisibility();
      status.textContent = "已导入：" + file.name;
      setter(encodeValue("workflow", cfg.workflow));
    } catch (e) {
      status.textContent = "导入失败：" + e.message;
    } finally {
      fileInput.value = "";
    }
  });

  root.append(modeSelect, wfSelect, importBtn, fileInput, status);
  syncVisibility();

  // 以服务端实际配置为准初始化，避免设置值过期
  apiGet("/config")
    .then((cfg) => {
      refreshWorkflows(cfg.workflows || [], cfg.workflow);
      if (cfg.mode === "workflow" || cfg.mode === "blank") {
        modeSelect.value = cfg.mode;
        syncVisibility();
      }
      status.textContent = cfg.mode
        ? "当前：" +
          (cfg.mode === "blank" ? "空白工作流" : shortName(cfg.workflow || ""))
        : "未设置";
    })
    .catch((e) => {
      status.textContent = "读取配置失败：" + e.message;
    });

  return root;
}

async function handleSettingChange(value) {
  const choice = decodeValue(value);
  try {
    const status = await apiGet("/config");
    const alreadyApplied =
      status.mode === choice.mode &&
      (choice.mode === "blank" || status.workflow === choice.workflow);
    if (alreadyApplied) return;

    const payload =
      choice.mode === "workflow"
        ? { mode: "workflow", workflow: choice.workflow }
        : { mode: "blank" };
    const result = await apiPost("/config", payload);
    await loadStartupGraph(result.graph, choice.workflow || null);
    showToast(
      choice.mode === "blank"
        ? "启动默认工作流已设为：空白工作流"
        : "启动默认工作流已设为：" + shortName(choice.workflow)
    );
  } catch (e) {
    showToast("保存失败：" + e.message, true);
  }
}

app.registerExtension({
  name: "ComfyUI.StartupWorkflow",
  async setup() {
    // 启动时按已保存配置加载默认工作流
    try {
      const status = await apiGet("/config");
      if (status.mode && status.graph) {
        await loadStartupGraph(status.graph, status.workflow || null);
        if (status.restored) {
          showToast("检测到默认工作流被 ComfyUI 更新覆盖，已自动恢复");
        }
      }
    } catch (e) {
      console.warn("[StartupWorkflow] cannot load startup config", e);
    }

    // 在 ComfyUI 设置菜单中注册选项，不在界面上放按钮
    const settings = app.ui && app.ui.settings;
    if (settings && typeof settings.addSetting === "function") {
      settings.addSetting({
        id: SETTING_ID,
        name: "启动默认工作流",
        tooltip:
          "选择 ComfyUI 启动时默认打开的工作流：空白工作流或用户工作流。选择后立即应用；ComfyUI 更新覆盖默认工作流时会自动刷回。",
        type: renderStartupWorkflowSetting,
        defaultValue: "blank",
        category: CATEGORY,
        onChange: handleSettingChange,
      });
    } else {
      console.warn("[StartupWorkflow] 当前前端不支持自定义设置项");
    }
  },
});
