<script setup lang="ts">
import {
  Plus,
  KeyRound,
  Stethoscope,
  Trash2,
  Sigma,
  CheckCircle2,
  AlertCircle,
  Loader2,
  Clock,
  PauseCircle,
  HardDrive,
} from "lucide-vue-next";
import { useTasksStore } from "@/stores/tasks";
import { useSettingsStore } from "@/stores/settings";
import type { TaskStatus } from "@/types";

const emit = defineEmits<{
  (e: "open-settings"): void;
  (e: "open-doctor"): void;
  (e: "open-backup"): void;
}>();

const tasksStore = useTasksStore();
const settingsStore = useSettingsStore();

function statusColor(status: TaskStatus) {
  switch (status) {
    case "completed":
      return "text-emerald-600";
    case "running":
      return "text-blue-600";
    case "waiting_hil":
      return "text-amber-600";
    case "failed":
      return "text-rose-600";
    default:
      return "text-slate-400";
  }
}

async function handleSelect(taskId: string) {
  try {
    await tasksStore.openTask(taskId);
  } catch (err: any) {
    window.alert(err?.message || "加载任务详情失败");
  }
}

async function handleDelete(e: MouseEvent, taskId: string) {
  e.stopPropagation();
  if (!window.confirm("确定要删除该任务及其本地生成的产物文件吗？")) return;
  try {
    await tasksStore.deleteTask(taskId);
  } catch (err: any) {
    window.alert(err?.message || "删除任务失败");
  }
}
</script>

<template>
  <aside
    class="w-64 shrink-0 bg-slate-100/80 border-r border-slate-200/80 flex flex-col h-full select-none"
  >
    <!-- macOS 交通灯顶部留白 + 拖拽区 -->
    <div class="titlebar-drag pt-8 px-4 pb-3 flex items-center gap-2.5">
      <div
        class="w-8 h-8 rounded-lg bg-gradient-to-br from-blue-600 to-indigo-600 text-white flex items-center justify-center shadow-sm"
      >
        <Sigma class="w-4 h-4" />
      </div>
      <div class="min-w-0">
        <h1 class="text-sm font-semibold text-slate-900 truncate">
          MathModel Studio
        </h1>
        <p class="text-[11px] text-slate-500">本地直连 API · 零积分</p>
      </div>
    </div>

    <!-- 新建任务按钮 -->
    <div class="px-3 pb-3">
      <button
        type="button"
        @click="tasksStore.startNewTaskView()"
        class="w-full flex items-center justify-center gap-2 py-2 px-3 rounded-lg bg-blue-600 hover:bg-blue-700 active:bg-blue-800 text-white text-sm font-medium shadow-sm transition-colors"
      >
        <Plus class="w-4 h-4" />
        新建建模任务
      </button>
    </div>

    <!-- 历史任务列表 -->
    <div class="px-3 pt-1 pb-1.5 text-[11px] font-medium text-slate-400 uppercase tracking-wider">
      历史任务 ({{ tasksStore.tasks.length }})
    </div>
    <div class="flex-1 overflow-y-auto px-2 space-y-1">
      <div
        v-if="tasksStore.tasks.length === 0"
        class="px-3 py-8 text-center text-xs text-slate-400"
      >
        暂无历史任务<br />点击上方按钮开始第一次建模
      </div>

      <div
        v-for="task in tasksStore.tasks"
        :key="task.task_id"
        class="group w-full rounded-lg transition-colors flex items-start gap-1 pr-1"
        :class="
          tasksStore.activeTaskId === task.task_id
            ? 'bg-white shadow-sm ring-1 ring-slate-200/80 text-slate-900'
            : 'hover:bg-slate-200/60 text-slate-700'
        "
      >
        <button
          type="button"
          @click="handleSelect(task.task_id)"
          class="flex-1 min-w-0 text-left px-2.5 py-2 flex items-start gap-2"
        >
          <div class="mt-0.5 shrink-0" :class="statusColor(task.status)">
            <Loader2 v-if="task.status === 'running'" class="w-3.5 h-3.5 animate-spin" />
            <PauseCircle v-else-if="task.status === 'waiting_hil'" class="w-3.5 h-3.5" />
            <CheckCircle2 v-else-if="task.status === 'completed'" class="w-3.5 h-3.5" />
            <AlertCircle v-else-if="task.status === 'failed'" class="w-3.5 h-3.5" />
            <Clock v-else class="w-3.5 h-3.5" />
          </div>
          <div class="min-w-0 flex-1">
            <div class="text-xs font-medium truncate">{{ task.title }}</div>
            <div class="text-[10px] text-slate-400 mt-0.5 flex items-center gap-1.5">
              <span class="uppercase">{{ task.template }}</span>
              <span>·</span>
              <span>{{ new Date(task.created_at).toLocaleDateString() }}</span>
            </div>
          </div>
        </button>

        <button
          type="button"
          title="删除任务"
          @click="handleDelete($event, task.task_id)"
          class="mt-1.5 opacity-0 group-hover:opacity-100 focus:opacity-100 p-1 rounded hover:bg-rose-50 hover:text-rose-600 text-slate-400 transition-opacity shrink-0"
        >
          <Trash2 class="w-3.5 h-3.5" />
        </button>
      </div>
    </div>

    <!-- 底部设置与环境状态 -->
    <div class="p-3 border-t border-slate-200/80 space-y-1.5 bg-slate-100/90">
      <button
        type="button"
        @click="emit('open-settings')"
        class="w-full flex items-center justify-between px-2.5 py-2 rounded-lg text-xs font-medium transition-colors"
        :class="
          settingsStore.isConfigured
            ? 'bg-white hover:bg-slate-50 text-slate-700 ring-1 ring-slate-200/80'
            : 'bg-amber-50 hover:bg-amber-100/80 text-amber-800 ring-1 ring-amber-200'
        "
      >
        <span class="flex items-center gap-2 truncate">
          <KeyRound class="w-3.5 h-3.5 shrink-0" />
          <span class="truncate">
            {{ settingsStore.isConfigured ? settingsStore.activeModelSummary : "配置大模型 API Key" }}
          </span>
        </span>
        <span
          class="w-2 h-2 rounded-full shrink-0"
          :class="settingsStore.isConfigured ? 'bg-emerald-500' : 'bg-amber-500'"
        />
      </button>

      <button
        type="button"
        @click="emit('open-backup')"
        class="w-full flex items-center gap-2 px-2.5 py-1.5 rounded-lg text-xs text-slate-600 hover:bg-slate-200/60 transition-colors"
      >
        <HardDrive class="w-3.5 h-3.5" />
        历史备份与迁移
      </button>

      <button
        type="button"
        @click="emit('open-doctor')"
        class="w-full flex items-center gap-2 px-2.5 py-1.5 rounded-lg text-xs text-slate-600 hover:bg-slate-200/60 transition-colors"
      >
        <Stethoscope class="w-3.5 h-3.5" />
        本地运行环境体检
      </button>
    </div>
  </aside>
</template>
