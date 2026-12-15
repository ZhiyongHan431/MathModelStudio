import { defineStore } from "pinia";
import { ref, computed } from "vue";
import { apiRequest, buildWsUrl } from "@/api/client";
import type {
  BuiltinExample,
  TaskDetail,
  TaskEvent,
  TaskSummary,
  WorkspaceFile,
} from "@/types";

export const useTasksStore = defineStore("tasks", () => {
  const tasks = ref<TaskSummary[]>([]);
  const examples = ref<BuiltinExample[]>([]);
  const activeTaskId = ref<string | null>(null);
  const activeTask = ref<TaskDetail | null>(null);
  const events = ref<TaskEvent[]>([]);
  const files = ref<WorkspaceFile[]>([]);
  const wsConnected = ref(false);
  const isRunning = ref(false);
  const revisionCount = ref(0);
  const paperVersion = ref(Date.now());

  let ws: WebSocket | null = null;
  let reconnectTimer: number | null = null;
  let reconnectAttempts = 0;
  let openSeq = 0;

  const codeCells = computed(() => {
    const cells: Array<{
      id: number;
      toolCallId?: string;
      title: string;
      subtask: string;
      code: string;
      result?: TaskEvent;
    }> = [];
    for (const ev of events.value) {
      if (ev.event_type === "code_cell") {
        cells.push({
          id: ev.id || cells.length + 1,
          toolCallId: ev.payload?.tool_call_id,
          title: ev.title,
          subtask: ev.payload?.subtask || "",
          code: ev.content,
        });
      } else if (ev.event_type === "code_result" && cells.length > 0) {
        const tcId = ev.payload?.tool_call_id;
        let target = tcId
          ? cells.find((c) => !c.result && c.toolCallId === tcId)
          : undefined;
        if (!target) {
          target = cells.find((c) => !c.result);
        }
        if (target) {
          target.result = ev;
        }
      }
    }
    return cells;
  });

  const writerSections = computed(() =>
    events.value.filter((e) => e.event_type === "writer_section")
  );

  const livePaperMarkdown = computed(() => {
    if (activeTask.value?.paper_markdown) {
      return activeTask.value.paper_markdown;
    }
    return writerSections.value.map((s) => s.content).join("\n\n---\n\n");
  });

  async function loadTasks() {
    tasks.value = await apiRequest<TaskSummary[]>("/api/tasks");
  }

  async function loadExamples() {
    examples.value = await apiRequest<BuiltinExample[]>("/api/examples");
  }

  function disconnectWs() {
    if (reconnectTimer !== null) {
      window.clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
    reconnectAttempts = 0;
    if (ws) {
      ws.onopen = null;
      ws.onmessage = null;
      ws.onerror = null;
      ws.onclose = null;
      try {
        ws.close();
      } catch {
        // ignore
      }
      ws = null;
    }
    wsConnected.value = false;
  }

  async function openTask(taskId: string) {
    const seq = ++openSeq;
    disconnectWs();
    activeTaskId.value = taskId;

    const data = await apiRequest<{
      task: TaskDetail;
      events: TaskEvent[];
      is_running: boolean;
      revision_count?: number;
    }>(`/api/tasks/${taskId}`);

    // 防止快速切换任务时旧请求覆盖新任务状态
    if (seq !== openSeq || activeTaskId.value !== taskId) return;

    activeTask.value = data.task;
    events.value = data.events;
    isRunning.value = data.is_running;
    revisionCount.value = data.revision_count || 0;
    paperVersion.value = Date.now();

    await refreshFiles(taskId);
    if (seq !== openSeq || activeTaskId.value !== taskId) return;

    // 仅当后端确实在内存中运行该任务时才建立 WebSocket 连接
    if (data.is_running) {
      connectWs(taskId);
    }
  }

  function connectWs(taskId: string) {
    disconnectWs();
    const lastId = events.value.reduce((m, e) => Math.max(m, e.id || 0), 0);
    const url = buildWsUrl(`/api/ws/tasks/${taskId}?after_id=${lastId}`);
    const socket = new WebSocket(url);
    ws = socket;

    socket.onopen = () => {
      if (ws !== socket) return;
      wsConnected.value = true;
      reconnectAttempts = 0;
    };

    socket.onmessage = async (msg) => {
      if (ws !== socket || activeTaskId.value !== taskId) return;
      let ev: TaskEvent;
      try {
        ev = JSON.parse(msg.data) as TaskEvent;
      } catch {
        return;
      }

      if (ev.id && events.value.some((e) => e.id === ev.id)) {
        return;
      }
      events.value.push(ev);

      const cur = activeTask.value;
      if (!cur || cur.task_id !== taskId) return;

      if (ev.stage) cur.stage = ev.stage;
      if (ev.event_type === "coordinator" && ev.payload?.plan) {
        cur.plan_json = ev.payload.plan;
        if (ev.payload.plan.title) cur.title = ev.payload.plan.title;
        loadTasks().catch(() => {});
      } else if (ev.event_type === "modeler" && ev.payload?.modeling) {
        cur.modeling_json = ev.payload.modeling;
      } else if (ev.event_type === "hil_request") {
        cur.status = "waiting_hil";
        if (ev.payload?.modeling) cur.modeling_json = ev.payload.modeling;
        loadTasks().catch(() => {});
      } else if (ev.event_type === "token_usage") {
        cur.prompt_tokens = ev.payload.prompt_tokens || 0;
        cur.completion_tokens = ev.payload.completion_tokens || 0;
      } else if (ev.event_type === "verify" && ev.payload?.report) {
        cur.verify_report = ev.payload.report;
      } else if (ev.event_type === "paper_updated") {
        if (ev.payload?.title) cur.title = ev.payload.title;
        if (ev.payload?.paper_markdown) cur.paper_markdown = ev.payload.paper_markdown;
        if (ev.payload?.report) cur.verify_report = ev.payload.report;
        if (typeof ev.payload?.revision_count === "number") {
          revisionCount.value = ev.payload.revision_count;
        }
        paperVersion.value = Date.now();
        await refreshFiles(taskId);
        loadTasks().catch(() => {});
      } else if (ev.event_type === "code_result") {
        if (ev.payload?.created_files?.length) {
          paperVersion.value = Date.now();
          refreshFiles(taskId).catch(() => {});
        }
      } else if (
        ev.event_type === "done" ||
        ev.event_type === "error" ||
        ev.event_type === "cancelled"
      ) {
        isRunning.value = false;
        disconnectWs();
        try {
          const latest = await apiRequest<{
            task: TaskDetail;
            is_running: boolean;
            revision_count?: number;
          }>(`/api/tasks/${taskId}`);
          if (activeTaskId.value === taskId) {
            activeTask.value = latest.task;
            if (typeof latest.revision_count === "number") {
              revisionCount.value = latest.revision_count;
            }
            paperVersion.value = Date.now();
            await refreshFiles(taskId);
          }
        } catch {
          // 即使拉取失败也避免界面卡在 running
          if (activeTask.value && activeTask.value.task_id === taskId) {
            activeTask.value.status =
              ev.event_type === "done"
                ? "completed"
                : ev.event_type === "cancelled"
                  ? "cancelled"
                  : "failed";
          }
        }
        loadTasks().catch(() => {});
      }
    };

    socket.onclose = (closeEvt) => {
      if (ws !== socket) return;
      wsConnected.value = false;
      ws = null;
      // 4004 表示任务已被删除，停止重连
      if (closeEvt.code === 4004) {
        isRunning.value = false;
        return;
      }
      if (activeTaskId.value === taskId && isRunning.value && reconnectAttempts < 8) {
        const delay = Math.min(1000 * 2 ** reconnectAttempts, 15000);
        reconnectAttempts += 1;
        reconnectTimer = window.setTimeout(async () => {
          if (activeTaskId.value !== taskId) return;
          try {
            const latest = await apiRequest<{
              task: TaskDetail;
              is_running: boolean;
              revision_count?: number;
            }>(`/api/tasks/${taskId}`);
            if (activeTaskId.value !== taskId) return;
            activeTask.value = latest.task;
            isRunning.value = latest.is_running;
            if (typeof latest.revision_count === "number") {
              revisionCount.value = latest.revision_count;
            }
            if (latest.is_running) {
              connectWs(taskId);
            } else {
              await refreshFiles(taskId);
              loadTasks().catch(() => {});
            }
          } catch {
            if (activeTaskId.value === taskId && isRunning.value) {
              connectWs(taskId);
            }
          }
        }, delay);
      }
    };
  }

  async function refreshFiles(taskId: string) {
    try {
      const res = await apiRequest<{ work_dir: string; files: WorkspaceFile[] }>(
        `/api/tasks/${taskId}/files`
      );
      if (activeTaskId.value === taskId) {
        files.value = res.files;
      }
    } catch {
      if (activeTaskId.value === taskId) {
        files.value = [];
      }
    }
  }

  async function createTask(payload: {
    problemText: string;
    template: string;
    language: string;
    outputFormat: string;
    enableHil: boolean;
    files: File[];
  }): Promise<string> {
    const form = new FormData();
    form.append("problem_text", payload.problemText);
    form.append("template", payload.template);
    form.append("language", payload.language);
    form.append("output_format", payload.outputFormat);
    form.append("enable_hil", String(payload.enableHil));
    for (const f of payload.files) {
      form.append("files", f);
    }
    const res = await apiRequest<{ task_id: string }>("/api/tasks", {
      method: "POST",
      body: form,
    });
    await loadTasks();
    await openTask(res.task_id);
    return res.task_id;
  }

  async function cancelActiveTask() {
    const taskId = activeTaskId.value;
    if (!taskId) return;
    const res = await apiRequest<{ ok: boolean; message: string }>(
      `/api/tasks/${taskId}/cancel`,
      { method: "POST" }
    );
    // 若后端已经不再运行或 WS 未连接，立即主动拉取最新状态避免卡死
    if (!res.ok || !wsConnected.value) {
      await openTask(taskId);
      await loadTasks();
    }
  }

  async function submitHilDecision(
    action: "approve" | "edit" | "cancel",
    editedModeling?: Record<string, any>,
    feedback?: string
  ) {
    const taskId = activeTaskId.value;
    if (!taskId) return;
    await apiRequest(`/api/tasks/${taskId}/hil`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        action,
        edited_modeling: editedModeling,
        feedback: feedback || "",
      }),
    });
    if (activeTask.value && activeTask.value.task_id === taskId) {
      if (action !== "cancel") {
        activeTask.value.status = "running";
      } else if (!wsConnected.value) {
        await openTask(taskId);
      }
    }
    loadTasks().catch(() => {});
  }

  async function sendRevision(instruction: string) {
    const taskId = activeTaskId.value;
    if (!taskId || !instruction.trim()) return;
    await apiRequest(`/api/tasks/${taskId}/revise`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ instruction: instruction.trim() }),
    });
    if (activeTaskId.value !== taskId) return;
    isRunning.value = true;
    if (activeTask.value) {
      activeTask.value.status = "running";
      activeTask.value.stage = "revision";
    }
    connectWs(taskId);
  }

  async function revertRevision() {
    const taskId = activeTaskId.value;
    if (!taskId) return;
    const res = await apiRequest<{
      ok: boolean;
      title?: string;
      paper_markdown: string;
      verify_report: any;
      revision_count: number;
    }>(`/api/tasks/${taskId}/revert`, { method: "POST" });
    if (activeTaskId.value !== taskId) return;
    if (activeTask.value) {
      if (res.title) activeTask.value.title = res.title;
      activeTask.value.paper_markdown = res.paper_markdown;
      activeTask.value.verify_report = res.verify_report;
    }
    revisionCount.value = res.revision_count;
    paperVersion.value = Date.now();
    await openTask(taskId);
    loadTasks().catch(() => {});
  }

  async function deleteTask(taskId: string) {
    await apiRequest(`/api/tasks/${taskId}`, { method: "DELETE" });
    if (activeTaskId.value === taskId) {
      openSeq += 1;
      disconnectWs();
      activeTaskId.value = null;
      activeTask.value = null;
      events.value = [];
      files.value = [];
      isRunning.value = false;
      revisionCount.value = 0;
    }
    await loadTasks();
  }

  function startNewTaskView() {
    openSeq += 1;
    disconnectWs();
    activeTaskId.value = null;
    activeTask.value = null;
    events.value = [];
    files.value = [];
    isRunning.value = false;
    revisionCount.value = 0;
  }

  return {
    tasks,
    examples,
    activeTaskId,
    activeTask,
    events,
    files,
    wsConnected,
    isRunning,
    revisionCount,
    paperVersion,
    codeCells,
    writerSections,
    livePaperMarkdown,
    loadTasks,
    loadExamples,
    openTask,
    refreshFiles,
    createTask,
    cancelActiveTask,
    submitHilDecision,
    sendRevision,
    revertRevision,
    deleteTask,
    startNewTaskView,
  };
});
