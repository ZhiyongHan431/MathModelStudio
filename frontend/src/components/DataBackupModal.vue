<script setup lang="ts">
import { ref, watch } from "vue";
import {
  X,
  Download,
  Upload,
  FolderOpen,
  HardDrive,
  CheckCircle2,
  AlertCircle,
  Loader2,
  ShieldCheck,
} from "lucide-vue-next";
import { apiRequest, buildApiUrl } from "@/api/client";
import { useTasksStore } from "@/stores/tasks";
import { useSettingsStore } from "@/stores/settings";

const props = defineProps<{ open: boolean }>();
const emit = defineEmits<{ (e: "close"): void }>();

const tasksStore = useTasksStore();
const settingsStore = useSettingsStore();

const info = ref<{
  data_dir: string;
  db_path: string;
  workspaces_dir: string;
  task_count: number;
} | null>(null);
const loadingInfo = ref(false);
const restoreSettings = ref(false);
const importing = ref(false);
const importMsg = ref("");
const importError = ref("");
const fileInputRef = ref<HTMLInputElement | null>(null);
const hasFinderReveal = Boolean(window.mathmodelDesktop?.revealInFinder);
const openFolderLabel =
  window.mathmodelDesktop?.platform === "darwin" ? "在 Finder 打开" : "在资源管理器打开";

async function loadInfo() {
  loadingInfo.value = true;
  importError.value = "";
  try {
    info.value = await apiRequest("/api/backup/info");
  } catch (err: any) {
    importError.value = err?.message || "读取数据目录信息失败";
  } finally {
    loadingInfo.value = false;
  }
}

watch(
  () => props.open,
  (isOpen) => {
    if (isOpen) {
      importMsg.value = "";
      importError.value = "";
      loadInfo();
    }
  }
);

async function openDataDir() {
  if (!info.value?.data_dir) return;
  if (window.mathmodelDesktop?.revealInFinder) {
    await window.mathmodelDesktop.revealInFinder(info.value.data_dir);
  }
}

async function handleImportFile(e: Event) {
  const input = e.target as HTMLInputElement;
  const file = input.files?.[0];
  input.value = "";
  if (!file) return;

  importing.value = true;
  importMsg.value = "";
  importError.value = "";
  try {
    const form = new FormData();
    form.append("file", file);
    const res = await apiRequest<{
      ok: boolean;
      imported_tasks: number;
      skipped_tasks: number;
      restored_settings: boolean;
    }>(`/api/backup/import?restore_settings=${restoreSettings.value}`, {
      method: "POST",
      body: form,
    });
    await Promise.all([
      tasksStore.loadTasks(),
      settingsStore.loadAll(),
      loadInfo(),
    ]);
    const parts = [`成功导入 ${res.imported_tasks} 条历史会话`];
    if (res.skipped_tasks > 0) {
      parts.push(`跳过 ${res.skipped_tasks} 条已存在任务`);
    }
    if (res.restored_settings) {
      parts.push("已同步 API 配置");
    }
    importMsg.value = parts.join("，") + "！";
  } catch (err: any) {
    importError.value = err?.message || "导入备份失败";
  } finally {
    importing.value = false;
  }
}
</script>

<template>
  <div
    v-if="open"
    class="titlebar-no-drag fixed inset-0 z-50 bg-slate-900/40 backdrop-blur-[2px] flex items-center justify-center p-4"
    @click.self="emit('close')"
  >
    <div
      class="bg-white rounded-2xl shadow-2xl border border-slate-200 w-full max-w-lg overflow-hidden flex flex-col"
    >
      <div class="px-6 py-4 border-b border-slate-100 flex items-center justify-between">
        <div>
          <h2 class="text-base font-semibold text-slate-900">历史数据备份与迁移</h2>
          <p class="text-xs text-slate-500 mt-0.5 flex items-center gap-1">
            <ShieldCheck class="w-3.5 h-3.5 text-emerald-600" />
            卸载重装不丢失 · 支持跨 Mac 一键迁移全部历史会话与论文
          </p>
        </div>
        <button
          type="button"
          @click="emit('close')"
          class="p-1.5 rounded-lg text-slate-400 hover:bg-slate-100 hover:text-slate-700"
        >
          <X class="w-4 h-4" />
        </button>
      </div>

      <div class="p-6 space-y-5">
        <!-- 当前保存目录卡片 -->
        <div class="rounded-xl bg-slate-50 border border-slate-200/80 p-4 space-y-2">
          <div class="flex items-center justify-between">
            <span class="text-xs font-semibold text-slate-700 flex items-center gap-1.5">
              <HardDrive class="w-3.5 h-3.5 text-blue-600" />
              当前独立数据目录
            </span>
            <span
              v-if="info"
              class="text-[11px] font-medium text-blue-700 bg-blue-50 px-2 py-0.5 rounded-full"
            >
              共 {{ info.task_count }} 条历史任务
            </span>
          </div>

          <div
            v-if="loadingInfo && !info"
            class="text-xs text-slate-400 flex items-center gap-1.5"
          >
            <Loader2 class="w-3.5 h-3.5 animate-spin" />
            正在读取目录信息...
          </div>
          <div v-else-if="info" class="space-y-2">
            <div class="text-[11px] font-mono text-slate-600 break-all bg-white px-2.5 py-2 rounded-lg border border-slate-200/70">
              {{ info.data_dir }}
            </div>
            <div class="flex items-center justify-between gap-2">
              <span class="text-[11px] text-slate-500">
                卸载旧版或更新软件时，该目录与全部历史会话会自动保留。
              </span>
              <button
                v-if="hasFinderReveal"
                type="button"
                @click="openDataDir"
                class="shrink-0 px-2.5 py-1 rounded-lg border border-slate-300 bg-white hover:bg-slate-100 text-[11px] font-medium text-slate-700 flex items-center gap-1"
              >
                <FolderOpen class="w-3 h-3" />
                {{ openFolderLabel }}
              </button>
            </div>
          </div>
        </div>

        <!-- 导出与导入操作 -->
        <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <a
            :href="buildApiUrl('/api/backup/export')"
            download="MathModelStudio_backup.zip"
            class="p-4 rounded-xl border border-slate-200 hover:border-blue-400 hover:bg-blue-50/30 transition-all flex flex-col gap-1.5"
          >
            <div class="text-xs font-semibold text-slate-900 flex items-center gap-1.5">
              <Download class="w-4 h-4 text-blue-600" />
              导出全部备份 (.zip)
            </div>
            <p class="text-[11px] text-slate-500 leading-relaxed">
              将所有历史会话、论文、Notebook、图表与配置打包为单个压缩文件。
            </p>
          </a>

          <button
            type="button"
            :disabled="importing"
            @click="fileInputRef?.click()"
            class="text-left p-4 rounded-xl border border-slate-200 hover:border-emerald-400 hover:bg-emerald-50/30 transition-all flex flex-col gap-1.5 disabled:opacity-60"
          >
            <div class="text-xs font-semibold text-slate-900 flex items-center gap-1.5">
              <Loader2 v-if="importing" class="w-4 h-4 text-emerald-600 animate-spin" />
              <Upload v-else class="w-4 h-4 text-emerald-600" />
              无损导入备份 (.zip)
            </div>
            <p class="text-[11px] text-slate-500 leading-relaxed">
              合并导入历史任务与产物，保留现有记录不覆盖，并自动修复文件路径。
            </p>
          </button>

          <input
            ref="fileInputRef"
            type="file"
            accept=".zip"
            class="hidden"
            @change="handleImportFile"
          />
        </div>

        <label class="flex items-center gap-2 text-xs text-slate-600 cursor-pointer">
          <input
            v-model="restoreSettings"
            type="checkbox"
            class="w-4 h-4 rounded border-slate-300 text-blue-600 focus:ring-blue-500"
          />
          <span>导入时覆盖当前的大模型 API Key 配置（不勾选则保留当前配置）</span>
        </label>

        <div
          v-if="importMsg"
          class="rounded-xl bg-emerald-50 border border-emerald-200 px-3.5 py-2.5 text-xs text-emerald-800 flex items-center gap-2"
        >
          <CheckCircle2 class="w-4 h-4 shrink-0" />
          <span>{{ importMsg }}</span>
        </div>

        <div
          v-if="importError"
          class="rounded-xl bg-rose-50 border border-rose-200 px-3.5 py-2.5 text-xs text-rose-800 flex items-center gap-2"
        >
          <AlertCircle class="w-4 h-4 shrink-0" />
          <span>{{ importError }}</span>
        </div>
      </div>

      <div class="px-6 py-3 bg-slate-50 border-t border-slate-200/80 flex justify-end">
        <button
          type="button"
          @click="emit('close')"
          class="px-4 py-1.5 rounded-lg text-xs font-medium bg-slate-900 text-white hover:bg-slate-800"
        >
          完成
        </button>
      </div>
    </div>
  </div>
</template>
