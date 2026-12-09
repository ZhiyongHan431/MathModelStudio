<script setup lang="ts">
import { ref, computed, watch } from "vue";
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
} from "lucide-vue-next";
import { useTasksStore } from "@/stores/tasks";
import { buildApiUrl } from "@/api/client";
import NotebookViewer from "./NotebookViewer.vue";
import PaperViewer from "./PaperViewer.vue";
import FilesDrawer from "./FilesDrawer.vue";

const tasksStore = useTasksStore();
const activeTab = ref<"modeling" | "notebook" | "paper">("modeling");
const filesDrawerOpen = ref(false);
const editingHil = ref(false);
const hilJsonText = ref("");
const hilError = ref("");

const task = computed(() => tasksStore.activeTask!);

// 随阶段自动切换右侧最佳视图（用户仍可随时手动切回）
watch(
  () => task.value?.stage,
  (stage) => {
    if (stage === "coding") activeTab.value = "notebook";
    else if (stage === "writing" || stage === "compiling" || stage === "done") {
      activeTab.value = "paper";
    }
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
  if (key === "done") return stages.length;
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

function openHilEditor() {
  hilJsonText.value = JSON.stringify(task.value.modeling_json || {}, null, 2);
  hilError.value = "";
  editingHil.value = true;
}

async function submitEditedHil() {
  hilError.value = "";
  try {
    const parsed = JSON.parse(hilJsonText.value);
    editingHil.value = false;
    await tasksStore.submitHilDecision("edit", parsed, "用户已微调建模方案");
  } catch (e: any) {
    hilError.value = `JSON 格式有误：${e?.message}`;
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
              task.status === "running"
                ? "执行中"
                : task.status === "waiting_hil"
                  ? "等待确认方案"
                  : task.status === "completed"
                    ? "已完成"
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
                  : stageIndex(task.stage) === idx && task.status === 'running'
                    ? 'bg-blue-600 text-white font-medium'
                    : 'bg-slate-100 text-slate-500'
              "
            >
              <CheckCircle2 v-if="stageIndex(task.stage) > idx" class="w-3 h-3" />
              <Loader2
                v-else-if="stageIndex(task.stage) === idx && task.status === 'running'"
                class="w-3 h-3 animate-spin"
              />
              {{ s.label }}
            </span>
          </template>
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
          v-if="tasksStore.isRunning || task.status === 'running' || task.status === 'waiting_hil'"
          type="button"
          @click="tasksStore.cancelActiveTask()"
          class="px-3 py-1.5 rounded-lg bg-rose-50 hover:bg-rose-100 text-rose-700 border border-rose-200 text-xs font-medium flex items-center gap-1.5"
        >
          <Square class="w-3 h-3 fill-current" />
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
      <div class="flex items-center gap-2 text-xs text-amber-900 font-medium">
        <PauseCircle class="w-4 h-4 text-amber-600 shrink-0" />
        <span>建模方案已生成并暂停：请查看右侧「建模方案」，确认无误后将启动本地 Python 代码求解。</span>
      </div>
      <div class="flex items-center gap-2">
        <button
          type="button"
          @click="openHilEditor"
          class="px-3 py-1.5 rounded-lg border border-amber-300 bg-white hover:bg-amber-100/50 text-amber-900 text-xs font-medium"
        >
          修改方案 JSON
        </button>
        <button
          type="button"
          @click="tasksStore.submitHilDecision('approve')"
          class="px-3.5 py-1.5 rounded-lg bg-amber-600 hover:bg-amber-700 text-white text-xs font-medium"
        >
          确认并继续求解
        </button>
      </div>
    </div>

    <!-- 主工作区：左侧进度日志 + 右侧多标签产物面板 -->
    <div class="flex-1 flex min-h-0 overflow-hidden">
      <!-- 左侧实时事件流 -->
      <section class="w-[34%] min-w-[280px] max-w-[420px] border-r border-slate-200/80 flex flex-col bg-slate-50/50">
        <div class="px-4 py-2.5 border-b border-slate-200/70 text-xs font-semibold text-slate-600 flex items-center justify-between">
          <span>执行动态</span>
          <span
            v-if="tasksStore.wsConnected"
            class="text-[10px] text-emerald-600 flex items-center gap-1"
          >
            <span class="w-1.5 h-1.5 rounded-full bg-emerald-500 animate-pulse" />
            实时连接
          </span>
        </div>

        <div class="flex-1 overflow-y-auto p-4 space-y-3">
          <div
            v-for="ev in timelineEvents"
            :key="ev.id"
            class="rounded-xl p-3 text-xs border shadow-sm"
            :class="{
              'bg-blue-50/80 border-blue-200 text-blue-900': ev.event_type === 'stage',
              'bg-rose-50 border-rose-200 text-rose-900': ev.event_type === 'error',
              'bg-emerald-50/80 border-emerald-200 text-emerald-900': ev.event_type === 'done' || ev.event_type === 'verify',
              'bg-white border-slate-200/80 text-slate-700': !['stage', 'error', 'done', 'verify'].includes(ev.event_type),
            }"
          >
            <div class="font-semibold flex items-center justify-between gap-2">
              <span class="flex items-center gap-1.5">
                <AlertCircle v-if="ev.event_type === 'error'" class="w-3.5 h-3.5 text-rose-600" />
                {{ ev.title || ev.event_type }}
              </span>
              <span class="text-[10px] opacity-60 uppercase">{{ ev.agent }}</span>
            </div>
            <p
              v-if="ev.content"
              class="mt-1.5 whitespace-pre-wrap leading-relaxed opacity-90 line-clamp-6"
            >
              {{ ev.content }}
            </p>
          </div>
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
                  v-for="sp in task.plan_json.subproblems || []"
                  :key="sp.id"
                  class="p-3.5 rounded-xl border border-slate-200/80 bg-white"
                >
                  <div class="text-xs font-semibold text-blue-700">
                    {{ sp.id?.toUpperCase() }} · {{ sp.title }}
                  </div>
                  <div class="text-xs text-slate-600 mt-1 leading-relaxed">
                    {{ sp.description }}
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

              <div v-if="task.modeling_json.assumptions?.length" class="p-4 rounded-xl border border-slate-200/80">
                <div class="text-xs font-semibold text-slate-800 mb-2">核心模型假设</div>
                <ul class="list-disc pl-5 space-y-1 text-xs text-slate-600">
                  <li v-for="(a, idx) in task.modeling_json.assumptions" :key="idx">{{ a }}</li>
                </ul>
              </div>

              <div
                v-for="(m, sid) in task.modeling_json.subproblem_models || {}"
                :key="sid"
                class="p-4 rounded-xl border border-blue-100 bg-blue-50/30 space-y-1.5"
              >
                <div class="text-xs font-semibold text-blue-900">
                  {{ String(sid).toUpperCase() }} 模型：{{ m.model_name }}
                </div>
                <p class="text-xs text-slate-700 whitespace-pre-wrap leading-relaxed">
                  {{ m.formulation }}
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
            :cells="tasksStore.codeCells"
          />

          <!-- Tab 3: Paper -->
          <PaperViewer
            v-else
            :task-id="task.task_id"
            :markdown="tasksStore.livePaperMarkdown"
            :files="tasksStore.files"
            :verify-report="task.verify_report"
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
      class="fixed inset-0 z-50 bg-slate-900/40 flex items-center justify-center p-4"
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
            @click="editingHil = false"
            class="px-3.5 py-1.5 rounded-lg text-xs text-slate-600 hover:bg-slate-100"
          >
            取消
          </button>
          <button
            type="button"
            @click="submitEditedHil"
            class="px-4 py-1.5 rounded-lg text-xs font-medium bg-blue-600 hover:bg-blue-700 text-white"
          >
            应用修改并开始求解
          </button>
        </div>
      </div>
    </div>
  </div>
</template>
