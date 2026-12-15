<script setup lang="ts">
import { ref, computed, watch, nextTick } from "vue";
import {
  Square,
  FolderOpen,
  Download,
  BookOpen,
  Code2,
  FileText,
  CheckCircle2,
  Loader2,
  PauseCircle,
  Cpu,
  AlertCircle,
  Send,
  RotateCcw,
  Sparkles,
} from "lucide-vue-next";
import { useTasksStore } from "@/stores/tasks";
import { buildApiUrl } from "@/api/client";
import NotebookViewer from "./NotebookViewer.vue";
import PaperViewer from "./PaperViewer.vue";
import FilesDrawer from "./FilesDrawer.vue";

const tasksStore = useTasksStore();
const task = computed(() => tasksStore.activeTask!);

function initialTabForStage(stage?: string): "modeling" | "notebook" | "paper" {
  if (stage === "coding") return "notebook";
  if (stage === "writing" || stage === "compiling" || stage === "verify" || stage === "done" || stage === "revision") {
    return "paper";
  }
  return "modeling";
}

const activeTab = ref<"modeling" | "notebook" | "paper">(
  initialTabForStage(tasksStore.activeTask?.stage)
);
const filesDrawerOpen = ref(false);
const editingHil = ref(false);
const hilJsonText = ref("");
const hilError = ref("");
const hilSubmitting = ref(false);
const hilActionError = ref("");

// 对话修改状态
const revisionInput = ref("");
const revisionError = ref("");
const sendingRevision = ref(false);
const reverting = ref(false);
const cancelling = ref(false);
const timelineRef = ref<HTMLElement | null>(null);

const quickPrompts = [
  { label: "精简摘要", text: "请把摘要精简到 400 字以内，更加突出各子问题的模型方法和核心量化指标。" },
  { label: "增强公式推导", text: "请补充并细化核心数学模型的公式推导过程，使每一步符号定义和推导衔接更严谨。" },
  { label: "补充对比模型", text: "请调用 Python 补充一个对比模型（如随机森林或岭回归）进行定量对比，生成对比柱状图并把对比表格与分析写入论文。" },
  { label: "美化重绘主图", text: "请重新绘制核心拟合图，增大标题和坐标轴字号，优化配色和图例排版，并确保论文正确展示新图。" },
  { label: "扩展模型评价", text: "请丰富「模型评价与推广」章节，补充更具针对性的局限性分析、适用边界与工程推广建议。" },
];

const isTaskBusy = computed(
  () =>
    tasksStore.isRunning ||
    task.value?.status === "running" ||
    task.value?.status === "waiting_hil"
);

// 严格依据已持久化落盘的 paper_markdown 判断是否可对话修改，避免未完成草稿触发 400
const hasFinalDraft = computed(() => Boolean(task.value?.paper_markdown?.trim()));
const canRevise = computed(() => hasFinalDraft.value && !isTaskBusy.value);

watch(
  () => task.value?.stage,
  (stage, prev) => {
    if (!stage || stage === prev) return;
    if (stage === "coding") activeTab.value = "notebook";
    else if (stage === "writing" || stage === "compiling") activeTab.value = "paper";
    else if (stage === "done" && prev !== "revision") activeTab.value = "paper";
  }
);

const stages = [
  { key: "parse", label: "拆题" },
  { key: "modeling", label: "建模" },
  { key: "coding", label: "求解绘图" },
  { key: "writing", label: "写作" },
  { key: "compiling", label: "排版" },
  { key: "verify", label: "验收" },
];

function stageIndex(key: string) {
  if (key === "done" || key === "revision") return stages.length;
  return stages.findIndex((s) => s.key === key);
}

const totalTokens = computed(
  () => (task.value?.prompt_tokens || 0) + (task.value?.completion_tokens || 0)
);

const timelineEvents = computed(() =>
  tasksStore.events.filter(
    (e) => !["token_usage", "code_cell", "code_result"].includes(e.event_type)
  )
);

watch(
  () => timelineEvents.value.length,
  async () => {
    await nextTick();
    if (timelineRef.value) {
      timelineRef.value.scrollTop = timelineRef.value.scrollHeight;
    }
  }
);

watch(
  () => tasksStore.events.length,
  () => {
    const last = tasksStore.events[tasksStore.events.length - 1];
    if (!last) return;
    if (last.stage === "revision" && last.event_type === "code_cell") {
      activeTab.value = "notebook";
    } else if (last.event_type === "paper_updated") {
      activeTab.value = "paper";
    }
  }
);

function formatModelName(m: any): string {
  return m && typeof m === "object" ? String(m.model_name || "") : "";
}

function formatModelFormulation(m: any): string {
  if (m && typeof m === "object") return String(m.formulation || "");
  return String(m ?? "");
}

function openHilEditor() {
  hilJsonText.value = JSON.stringify(task.value.modeling_json || {}, null, 2);
  hilError.value = "";
  editingHil.value = true;
}

async function handleApproveHil() {
  if (hilSubmitting.value) return;
  hilActionError.value = "";
  hilSubmitting.value = true;
  try {
    await tasksStore.submitHilDecision("approve");
  } catch (e: any) {
    hilActionError.value = e?.message || "确认失败";
  } finally {
    hilSubmitting.value = false;
  }
}

async function submitEditedHil() {
  if (hilSubmitting.value) return;
  hilError.value = "";
  let parsed: unknown;
  try {
    parsed = JSON.parse(hilJsonText.value);
  } catch (e: any) {
    hilError.value = `JSON 格式有误：${e?.message}`;
    return;
  }
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
    hilError.value = "建模方案必须是一个 JSON 对象（{ ... }）";
    return;
  }

  hilSubmitting.value = true;
  try {
    await tasksStore.submitHilDecision(
      "edit",
      parsed as Record<string, any>,
      "用户已微调建模方案"
    );
    editingHil.value = false;
  } catch (e: any) {
    hilError.value = `提交修改失败：${e?.message || "未知错误"}`;
  } finally {
    hilSubmitting.value = false;
  }
}

async function handleCancelTask() {
  if (cancelling.value) return;
  cancelling.value = true;
  try {
    await tasksStore.cancelActiveTask();
  } catch (e: any) {
    revisionError.value = e?.message || "停止任务失败";
  } finally {
    cancelling.value = false;
  }
}

async function handleSendRevision() {
  const text = revisionInput.value.trim();
  if (!text || !canRevise.value || sendingRevision.value) return;
  revisionError.value = "";
  sendingRevision.value = true;
  try {
    await tasksStore.sendRevision(text);
    revisionInput.value = "";
  } catch (e: any) {
    revisionError.value = e?.message || "发送修改意见失败";
  } finally {
    sendingRevision.value = false;
  }
}

function handleComposerKeydown(e: KeyboardEvent) {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    handleSendRevision();
  }
}

async function handleRevert() {
  if (reverting.value || isTaskBusy.value || tasksStore.revisionCount === 0) return;
  if (!window.confirm("确定要撤回最近一次修改并恢复到上一版论文吗？")) return;
  revisionError.value = "";
  reverting.value = true;
  try {
    await tasksStore.revertRevision();
    activeTab.value = "paper";
  } catch (e: any) {
    revisionError.value = e?.message || "撤回失败";
  } finally {
    reverting.value = false;
  }
}
</script>

<template>
  <div v-if="task" class="flex-1 h-full flex flex-col overflow-hidden bg-white">
    <!-- 顶部状态栏（保留 macOS 窗口拖拽区） -->
    <header class="titlebar-drag pt-7 pb-3 px-5 border-b border-slate-200/80 bg-white flex flex-wrap items-center justify-between gap-3">
      <div class="min-w-0 flex-1 titlebar-no-drag">
        <div class="flex items-center gap-2">
          <h2 class="text-sm font-semibold text-slate-900 truncate">
            {{ task.title }}
          </h2>
          <span
            class="text-[11px] px-2 py-0.5 rounded-full font-medium shrink-0"
            :class="{
              'bg-blue-50 text-blue-700': task.status === 'running',
              'bg-amber-50 text-amber-700': task.status === 'waiting_hil',
              'bg-emerald-50 text-emerald-700': task.status === 'completed',
              'bg-rose-50 text-rose-700': task.status === 'failed',
              'bg-slate-100 text-slate-600': task.status === 'cancelled' || task.status === 'pending',
            }"
          >
            {{
              task.status === "running" && task.stage === "revision"
                ? "对话修改中"
                : task.status === "running"
                  ? "执行中"
                  : task.status === "waiting_hil"
                    ? "等待确认方案"
                    : task.status === "completed"
                      ? "已完成 · 可对话精修"
                      : task.status === "failed"
                        ? "执行失败"
                        : "已停止"
            }}
          </span>
        </div>

        <!-- 6 阶段进度条 -->
        <div class="flex items-center gap-1.5 mt-2 overflow-x-auto">
          <template v-for="(s, idx) in stages" :key="s.key">
            <span
              class="text-[11px] px-2 py-0.5 rounded-md flex items-center gap-1 transition-colors"
              :class="
                stageIndex(task.stage) > idx
                  ? 'bg-emerald-50 text-emerald-700 font-medium'
                  : stageIndex(task.stage) === idx && task.status === 'waiting_hil'
                    ? 'bg-amber-100 text-amber-800 font-medium'
                    : stageIndex(task.stage) === idx && task.status === 'running'
                      ? 'bg-blue-600 text-white font-medium'
                      : 'bg-slate-100 text-slate-500'
              "
            >
              <CheckCircle2 v-if="stageIndex(task.stage) > idx" class="w-3 h-3" />
              <PauseCircle
                v-else-if="stageIndex(task.stage) === idx && task.status === 'waiting_hil'"
                class="w-3 h-3"
              />
              <Loader2
                v-else-if="stageIndex(task.stage) === idx && task.status === 'running'"
                class="w-3 h-3 animate-spin"
              />
              {{ s.label }}
            </span>
          </template>
          <span
            v-if="task.stage === 'revision' && task.status === 'running'"
            class="text-[11px] px-2 py-0.5 rounded-md bg-indigo-600 text-white font-medium flex items-center gap-1"
          >
            <Loader2 class="w-3 h-3 animate-spin" />
            对话精修
          </span>
        </div>
      </div>

      <!-- 右侧操作按钮 -->
      <div class="flex items-center gap-2 titlebar-no-drag shrink-0">
        <div
          class="hidden lg:flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-slate-50 border border-slate-200/80 text-[11px] text-slate-600 font-mono"
          title="仅统计直连厂商 API 的本地 Token 消耗，无任何平台积分扣费"
        >
          <Cpu class="w-3.5 h-3.5 text-slate-400" />
          {{ totalTokens.toLocaleString() }} tokens
        </div>

        <button
          v-if="isTaskBusy"
          type="button"
          :disabled="cancelling"
          @click="handleCancelTask"
          class="px-3 py-1.5 rounded-lg bg-rose-50 hover:bg-rose-100 text-rose-700 border border-rose-200 text-xs font-medium flex items-center gap-1.5 disabled:opacity-60"
        >
          <Loader2 v-if="cancelling" class="w-3 h-3 animate-spin" />
          <Square v-else class="w-3 h-3 fill-current" />
          停止运行
        </button>

        <button
          type="button"
          @click="filesDrawerOpen = true"
          class="px-3 py-1.5 rounded-lg border border-slate-200 hover:bg-slate-50 text-slate-700 text-xs font-medium flex items-center gap-1.5"
        >
          <FolderOpen class="w-3.5 h-3.5" />
          文件 ({{ tasksStore.files.length }})
        </button>

        <a
          :href="buildApiUrl(`/api/tasks/${task.task_id}/files/download-zip`)"
          :download="`mathmodel_${task.task_id}.zip`"
          class="px-3 py-1.5 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-xs font-medium flex items-center gap-1.5"
        >
          <Download class="w-3.5 h-3.5" />
          打包下载
        </a>
      </div>
    </header>

    <!-- HIL 人机确认操作横幅 -->
    <div
      v-if="task.status === 'waiting_hil'"
      class="px-5 py-3 bg-amber-50 border-b border-amber-200 flex flex-wrap items-center justify-between gap-3"
    >
      <div class="space-y-1">
        <div class="flex items-center gap-2 text-xs text-amber-900 font-medium">
          <PauseCircle class="w-4 h-4 text-amber-600 shrink-0" />
          <span>建模方案已生成并暂停：请查看右侧「建模方案」，确认无误后将启动本地 Python 代码求解。</span>
        </div>
        <p v-if="hilActionError" class="text-[11px] text-rose-600 pl-6">{{ hilActionError }}</p>
      </div>
      <div class="flex items-center gap-2">
        <button
          type="button"
          :disabled="hilSubmitting"
          @click="openHilEditor"
          class="px-3 py-1.5 rounded-lg border border-amber-300 bg-white hover:bg-amber-100/50 text-amber-900 text-xs font-medium disabled:opacity-60"
        >
          修改方案 JSON
        </button>
        <button
          type="button"
          :disabled="hilSubmitting"
          @click="handleApproveHil"
          class="px-3.5 py-1.5 rounded-lg bg-amber-600 hover:bg-amber-700 text-white text-xs font-medium flex items-center gap-1.5 disabled:opacity-60"
        >
          <Loader2 v-if="hilSubmitting" class="w-3.5 h-3.5 animate-spin" />
          确认并继续求解
        </button>
      </div>
    </div>

    <!-- 主工作区：左侧实时日志+对话修改 + 右侧多标签产物面板 -->
    <div class="flex-1 flex min-h-0 overflow-hidden">
      <!-- 左侧实时事件流与对话精修区 -->
      <section class="w-[36%] min-w-[300px] max-w-[440px] border-r border-slate-200/80 flex flex-col bg-slate-50/50">
        <div class="px-4 py-2.5 border-b border-slate-200/70 text-xs font-semibold text-slate-600 flex items-center justify-between">
          <span>执行动态与对话修改</span>
          <div class="flex items-center gap-2">
            <button
              v-if="tasksStore.revisionCount > 0 && !isTaskBusy"
              type="button"
              :disabled="reverting"
              @click="handleRevert"
              class="text-[11px] font-medium text-slate-600 hover:text-blue-700 flex items-center gap-1 px-2 py-0.5 rounded-md border border-slate-200 bg-white hover:border-blue-300 transition-colors"
              title="撤回最近一次对话修改，恢复上一版论文并重新导出"
            >
              <RotateCcw class="w-3 h-3" />
              撤回 (v{{ tasksStore.revisionCount }})
            </button>
            <span
              v-if="tasksStore.wsConnected"
              class="text-[10px] text-emerald-600 flex items-center gap-1"
            >
              <span class="w-1.5 h-1.5 rounded-full bg-emerald-500 animate-pulse" />
              实时连接
            </span>
          </div>
        </div>

        <div ref="timelineRef" class="flex-1 overflow-y-auto p-4 space-y-3">
          <div
            v-for="ev in timelineEvents"
            :key="ev.id"
            class="rounded-xl p-3 text-xs border shadow-sm"
            :class="{
              'bg-blue-600 border-blue-600 text-white ml-6': ev.event_type === 'user_revision',
              'bg-indigo-50/90 border-indigo-200 text-indigo-950 mr-2': ev.event_type === 'revision_reply' || ev.event_type === 'paper_updated',
              'bg-blue-50/80 border-blue-200 text-blue-900': ev.event_type === 'stage',
              'bg-rose-50 border-rose-200 text-rose-900': ev.event_type === 'error',
              'bg-amber-50 border-amber-200 text-amber-900': ev.event_type === 'cancelled',
              'bg-emerald-50/80 border-emerald-200 text-emerald-900': ev.event_type === 'done' || ev.event_type === 'verify',
              'bg-white border-slate-200/80 text-slate-700': !['user_revision', 'revision_reply', 'paper_updated', 'stage', 'error', 'cancelled', 'done', 'verify'].includes(ev.event_type),
            }"
          >
            <div class="font-semibold flex items-center justify-between gap-2">
              <span class="flex items-center gap-1.5">
                <AlertCircle v-if="ev.event_type === 'error'" class="w-3.5 h-3.5 text-rose-600" />
                <Sparkles
                  v-else-if="ev.event_type === 'revision_reply' || ev.event_type === 'paper_updated'"
                  class="w-3.5 h-3.5 text-indigo-600"
                />
                {{ ev.title || ev.event_type }}
              </span>
              <span class="text-[10px] opacity-60 uppercase">{{ ev.agent }}</span>
            </div>
            <p
              v-if="ev.content"
              class="mt-1.5 whitespace-pre-wrap leading-relaxed break-words"
              :class="
                ['user_revision', 'revision_reply', 'paper_updated', 'error', 'cancelled'].includes(ev.event_type)
                  ? ''
                  : 'opacity-90 line-clamp-6'
              "
            >
              {{ ev.content }}
            </p>
          </div>
        </div>

        <!-- 底部多轮对话修改输入框（仅在完整初稿已落盘后激活） -->
        <div
          v-if="hasFinalDraft"
          class="p-3 border-t border-slate-200/80 bg-white space-y-2"
        >
          <div class="flex flex-wrap gap-1.5">
            <button
              v-for="qp in quickPrompts"
              :key="qp.label"
              type="button"
              :disabled="!canRevise"
              @click="revisionInput = qp.text"
              class="text-[10.5px] px-2 py-0.5 rounded-full bg-slate-100 hover:bg-blue-50 hover:text-blue-700 text-slate-600 border border-slate-200/80 transition-colors disabled:opacity-40"
            >
              {{ qp.label }}
            </button>
          </div>

          <div class="relative flex items-end gap-2">
            <textarea
              v-model="revisionInput"
              rows="2"
              :disabled="!canRevise"
              @keydown="handleComposerKeydown"
              placeholder="继续对话修改初稿：改摘要、补公式、重画图、加对比模型…（Enter 发送，Shift+Enter 换行）"
              class="flex-1 rounded-xl border border-slate-300 px-3 py-2 text-xs leading-relaxed focus:outline-none focus:ring-2 focus:ring-blue-500/30 focus:border-blue-500 resize-none disabled:bg-slate-50 disabled:text-slate-400"
            />
            <button
              type="button"
              :disabled="!canRevise || !revisionInput.trim() || sendingRevision"
              @click="handleSendRevision"
              class="shrink-0 h-9 px-3 rounded-xl bg-blue-600 hover:bg-blue-700 active:bg-blue-800 text-white text-xs font-medium flex items-center gap-1 shadow-sm disabled:opacity-40 transition-colors"
              title="发送修改意见"
            >
              <Loader2 v-if="sendingRevision || (isTaskBusy && task.stage === 'revision')" class="w-3.5 h-3.5 animate-spin" />
              <Send v-else class="w-3.5 h-3.5" />
              发送
            </button>
          </div>

          <p v-if="revisionError" class="text-[11px] text-rose-600">
            {{ revisionError }}
          </p>
        </div>
      </section>

      <!-- 右侧多标签工作区 -->
      <section class="flex-1 flex flex-col min-w-0 bg-white">
        <div class="px-4 border-b border-slate-200/80 flex items-center gap-1 bg-slate-50/40">
          <button
            type="button"
            @click="activeTab = 'modeling'"
            class="px-3.5 py-2.5 text-xs font-medium border-b-2 flex items-center gap-1.5 transition-colors"
            :class="
              activeTab === 'modeling'
                ? 'border-blue-600 text-blue-700'
                : 'border-transparent text-slate-500 hover:text-slate-800'
            "
          >
            <BookOpen class="w-3.5 h-3.5" />
            建模方案
          </button>
          <button
            type="button"
            @click="activeTab = 'notebook'"
            class="px-3.5 py-2.5 text-xs font-medium border-b-2 flex items-center gap-1.5 transition-colors"
            :class="
              activeTab === 'notebook'
                ? 'border-blue-600 text-blue-700'
                : 'border-transparent text-slate-500 hover:text-slate-800'
            "
          >
            <Code2 class="w-3.5 h-3.5" />
            代码 Notebook ({{ tasksStore.codeCells.length }})
          </button>
          <button
            type="button"
            @click="activeTab = 'paper'"
            class="px-3.5 py-2.5 text-xs font-medium border-b-2 flex items-center gap-1.5 transition-colors"
            :class="
              activeTab === 'paper'
                ? 'border-blue-600 text-blue-700'
                : 'border-transparent text-slate-500 hover:text-slate-800'
            "
          >
            <FileText class="w-3.5 h-3.5" />
            论文预览
          </button>
        </div>

        <div class="flex-1 min-h-0 overflow-hidden">
          <!-- Tab 1: 拆题与建模方案 -->
          <div
            v-if="activeTab === 'modeling'"
            class="h-full overflow-y-auto p-6 space-y-6"
          >
            <div v-if="task.plan_json" class="space-y-3">
              <h3 class="text-sm font-semibold text-slate-900">题目拆解</h3>
              <p class="text-xs text-slate-600 leading-relaxed bg-slate-50 p-3.5 rounded-xl border border-slate-200/70">
                {{ task.plan_json.background }}
              </p>
              <div class="grid grid-cols-1 gap-2.5">
                <div
                  v-for="(sp, idx) in task.plan_json.subproblems || []"
                  :key="String(sp?.id ?? idx)"
                  class="p-3.5 rounded-xl border border-slate-200/80 bg-white"
                >
                  <div class="text-xs font-semibold text-blue-700">
                    {{ String(sp?.id ?? `Q${idx + 1}`).toUpperCase() }} · {{ sp?.title || "子问题" }}
                  </div>
                  <div class="text-xs text-slate-600 mt-1 leading-relaxed">
                    {{ sp?.description || "" }}
                  </div>
                </div>
              </div>
            </div>

            <div v-if="task.modeling_json" class="space-y-4">
              <h3 class="text-sm font-semibold text-slate-900">数学建模方案</h3>

              <div v-if="task.modeling_json.eda_plan" class="p-4 rounded-xl bg-slate-50 border border-slate-200/70">
                <div class="text-xs font-semibold text-slate-800 mb-1">探索性数据分析 (EDA)</div>
                <p class="text-xs text-slate-600 leading-relaxed">{{ task.modeling_json.eda_plan }}</p>
              </div>

              <div v-if="Array.isArray(task.modeling_json.assumptions) && task.modeling_json.assumptions.length" class="p-4 rounded-xl border border-slate-200/80">
                <div class="text-xs font-semibold text-slate-800 mb-2">核心模型假设</div>
                <ul class="list-disc pl-5 space-y-1 text-xs text-slate-600">
                  <li v-for="(a, idx) in task.modeling_json.assumptions" :key="idx">{{ a }}</li>
                </ul>
              </div>

              <div
                v-for="(m, sid) in task.modeling_json.subproblem_models || {}"
                :key="String(sid)"
                class="p-4 rounded-xl border border-blue-100 bg-blue-50/30 space-y-1.5"
              >
                <div class="text-xs font-semibold text-blue-900">
                  {{ String(sid).toUpperCase() }} 模型：{{ formatModelName(m) }}
                </div>
                <p class="text-xs text-slate-700 whitespace-pre-wrap leading-relaxed">
                  {{ formatModelFormulation(m) }}
                </p>
              </div>

              <div v-if="task.modeling_json.sensitivity_plan" class="p-4 rounded-xl bg-slate-50 border border-slate-200/70">
                <div class="text-xs font-semibold text-slate-800 mb-1">灵敏度与鲁棒性检验计划</div>
                <p class="text-xs text-slate-600 leading-relaxed">{{ task.modeling_json.sensitivity_plan }}</p>
              </div>
            </div>

            <div
              v-if="!task.plan_json && !task.modeling_json"
              class="h-64 flex items-center justify-center text-xs text-slate-400"
            >
              正在解析赛题与推导数学模型...
            </div>
          </div>

          <!-- Tab 2: Notebook -->
          <NotebookViewer
            v-else-if="activeTab === 'notebook'"
            :task-id="task.task_id"
            :is-task-busy="isTaskBusy"
            :cache-key="tasksStore.paperVersion"
            :cells="tasksStore.codeCells"
          />

          <!-- Tab 3: Paper -->
          <PaperViewer
            v-else
            :task-id="task.task_id"
            :markdown="tasksStore.livePaperMarkdown"
            :files="tasksStore.files"
            :verify-report="task.verify_report"
            :cache-key="tasksStore.paperVersion"
          />
        </div>
      </section>
    </div>

    <!-- 文件抽屉 -->
    <FilesDrawer
      :open="filesDrawerOpen"
      :task-id="task.task_id"
      :work-dir="task.work_dir"
      :files="tasksStore.files"
      @close="filesDrawerOpen = false"
    />

    <!-- HIL JSON 编辑弹窗 -->
    <div
      v-if="editingHil"
      class="titlebar-no-drag fixed inset-0 z-50 bg-slate-900/40 flex items-center justify-center p-4"
      @click.self="editingHil = false"
    >
      <div class="bg-white rounded-2xl shadow-2xl border border-slate-200 w-full max-w-2xl p-5 space-y-3">
        <h3 class="text-sm font-semibold text-slate-900">微调建模方案（JSON）</h3>
        <textarea
          v-model="hilJsonText"
          rows="16"
          class="w-full font-mono text-xs rounded-xl border border-slate-300 p-3 focus:outline-none focus:ring-2 focus:ring-blue-500/30"
        />
        <p v-if="hilError" class="text-xs text-rose-600">{{ hilError }}</p>
        <div class="flex justify-end gap-2">
          <button
            type="button"
            :disabled="hilSubmitting"
            @click="editingHil = false"
            class="px-3.5 py-1.5 rounded-lg text-xs text-slate-600 hover:bg-slate-100"
          >
            取消
          </button>
          <button
            type="button"
            :disabled="hilSubmitting"
            @click="submitEditedHil"
            class="px-4 py-1.5 rounded-lg text-xs font-medium bg-blue-600 hover:bg-blue-700 text-white flex items-center gap-1.5 disabled:opacity-60"
          >
            <Loader2 v-if="hilSubmitting" class="w-3.5 h-3.5 animate-spin" />
            应用修改并开始求解
          </button>
        </div>
      </div>
    </div>
  </div>
</template>
