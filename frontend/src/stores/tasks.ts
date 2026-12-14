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

  const codeCells = computed(() => {
    const cells: Array<{
      id: number;
      title: string;
      subtask: string;
      code: string;
      result?: TaskEvent;
    }> = [];
    for (const ev of events.value) {
      if (ev.event_type === "code_cell") {
        cells.push({
          id: ev.id || cells.length + 1,
          title: ev.title,
          subtask: ev.payload?.subtask || "",
          code: ev.content,
        });
      } else if (ev.event_type === "code_result" && cells.length > 0) {
        const last = cells[cells.length - 1];
        if (!last.result) {
          last.result = ev;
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
    if (ws) {
      ws.onclose = null;
      ws.close();
      ws = null;
    }
    wsConnected.value = false;
  }

  async function openTask(taskId: string) {
    disconnectWs();
    activeTaskId.value = taskId;
    const data = await apiRequest<{
      task: TaskDetail;
      events: TaskEvent[];
      is_running: boolean;
      revision_count?: number;
    }>(`/api/tasks/${taskId}`);
    activeTask.value = data.task;
    events.value = data.events;
    isRunning.value = data.is_running;
    revisionCount.value = data.revision_count || 0;
    paperVersion.value = Date.now();
    await refreshFiles(taskId);

    if (
      data.is_running ||
      data.task.status === "running" ||
      data.task.status === "pending" ||
      data.task.status === "waiting_hil"
    ) {
      connectWs(taskId);
    }
  }

  function connectWs(taskId: string) {
    disconnectWs();
    const lastId = events.value.reduce((m, e) => Math.max(m, e.id || 0), 0);
    const url = buildWsUrl(`/api/ws/tasks/${taskId}?after_id=${lastId}`);
    ws = new WebSocket(url);

    ws.onopen = () => {
      wsConnected.value = true;
    };

    ws.onmessage = async (msg) => {
      try {
        const ev = JSON.parse(msg.data) as TaskEvent;
        if (ev.id && events.value.some((e) => e.id === ev.id)) {
          return;
        }
        events.value.push(ev);

        // 实时同步任务关键状态到 activeTask 与左侧列表
        if (activeTask.value && activeTask.value.task_id === taskId) {
          if (ev.stage) activeTask.value.stage = ev.stage;
          if (ev.event_type === "coordinator" && ev.payload?.plan) {
            activeTask.value.plan_json = ev.payload.plan;
            if (ev.payload.plan.title) {
              activeTask.value.title = ev.payload.plan.title;
            }
            loadTasks();
          } else if (ev.event_type === "modeler" && ev.payload?.modeling) {
            activeTask.value.modeling_json = ev.payload.modeling;
          } else if (ev.event_type === "hil_request") {
            activeTask.value.status = "waiting_hil";
            if (ev.payload?.modeling) {
              activeTask.value.modeling_json = ev.payload.modeling;
            }
          } else if (ev.event_type === "token_usage") {
            activeTask.value.prompt_tokens = ev.payload.prompt_tokens || 0;
            activeTask.value.completion_tokens =
              ev.payload.completion_tokens || 0;
          } else if (ev.event_type === "verify" && ev.payload?.report) {
            activeTask.value.verify_report = ev.payload.report;
          } else if (ev.event_type === "paper_updated") {
            if (ev.payload?.paper_markdown) {
              activeTask.value.paper_markdown = ev.payload.paper_markdown;
            }
            if (ev.payload?.report) {
              activeTask.value.verify_report = ev.payload.report;
            }
            if (typeof ev.payload?.revision_count === "number") {
              revisionCount.value = ev.payload.revision_count;
            }
            paperVersion.value = Date.now();
            await refreshFiles(taskId);
          } else if (ev.event_type === "code_result") {
            if (ev.payload?.created_files?.length) {
              paperVersion.value = Date.now();
              refreshFiles(taskId);
            }
          } else if (ev.event_type === "done" || ev.event_type === "error") {
            isRunning.value = false;
            const latest = await apiRequest<{
              task: TaskDetail;
              is_running: boolean;
              revision_count?: number;
            }>(`/api/tasks/${taskId}`);
            activeTask.value = latest.task;
            if (typeof latest.revision_count === "number") {
              revisionCount.value = latest.revision_count;
            }
            paperVersion.value = Date.now();
            await refreshFiles(taskId);
            await loadTasks();
            disconnectWs();
          }
        }
      } catch {
        // ignore malformed message
      }
    };

    ws.onclose = () => {
      wsConnected.value = false;
      if (activeTaskId.value === taskId && isRunning.value) {
        reconnectTimer = window.setTimeout(() => connectWs(taskId), 2000);
      }
    };
  }

  async function refreshFiles(taskId: string) {
    try {
      const res = await apiRequest<{ work_dir: string; files: WorkspaceFile[] }>(
        `/api/tasks/${taskId}/files`
      );
      files.value = res.files;
    } catch {
      files.value = [];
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
    if (!activeTaskId.value) return;
    await apiRequest(`/api/tasks/${activeTaskId.value}/cancel`, {
      method: "POST",
    });
    isRunning.value = false;
    await loadTasks();
  }

  async function submitHilDecision(
    action: "approve" | "edit" | "cancel",
    editedModeling?: Record<string, any>,
    feedback?: string
  ) {
    if (!activeTaskId.value) return;
    await apiRequest(`/api/tasks/${activeTaskId.value}/hil`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        action,
        edited_modeling: editedModeling,
        feedback: feedback || "",
      }),
    });
    if (activeTask.value && action !== "cancel") {
      activeTask.value.status = "running";
    }
  }

  async function sendRevision(instruction: string) {
    if (!activeTaskId.value || !instruction.trim()) return;
    const taskId = activeTaskId.value;
    await apiRequest(`/api/tasks/${taskId}/revise`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ instruction: instruction.trim() }),
    });
    isRunning.value = true;
    if (activeTask.value) {
      activeTask.value.status = "running";
      activeTask.value.stage = "revision";
    }
    connectWs(taskId);
  }

  async function revertRevision() {
    if (!activeTaskId.value) return;
    const taskId = activeTaskId.value;
    const res = await apiRequest<{
      ok: boolean;
      paper_markdown: string;
      verify_report: any;
      revision_count: number;
    }>(`/api/tasks/${taskId}/revert`, { method: "POST" });
    if (activeTask.value) {
      activeTask.value.paper_markdown = res.paper_markdown;
      activeTask.value.verify_report = res.verify_report;
    }
    revisionCount.value = res.revision_count;
    paperVersion.value = Date.now();
    await openTask(taskId);
  }

  async function deleteTask(taskId: string) {
    await apiRequest(`/api/tasks/${taskId}`, { method: "DELETE" });
    if (activeTaskId.value === taskId) {
      disconnectWs();
      activeTaskId.value = null;
      activeTask.value = null;
      events.value = [];
      files.value = [];
    }
    await loadTasks();
  }

  function startNewTaskView() {
    disconnectWs();
    activeTaskId.value = null;
    activeTask.value = null;
    events.value = [];
    files.value = [];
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
