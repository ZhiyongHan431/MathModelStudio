<script setup lang="ts">
import { X, Download, FolderOpen, FileText, Image, Code2, Database } from "lucide-vue-next";
import { buildApiUrl, apiRequest } from "@/api/client";
import type { WorkspaceFile } from "@/types";

const props = defineProps<{
  open: boolean;
  taskId: string;
  workDir: string;
  files: WorkspaceFile[];
}>();

const emit = defineEmits<{ (e: "close"): void }>();

function formatSize(bytes: number) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(2)} MB`;
}

async function openInFinder() {
  if (window.mathmodelDesktop?.revealInFinder) {
    await window.mathmodelDesktop.revealInFinder(props.workDir);
    return;
  }
  await apiRequest(`/api/tasks/${props.taskId}/files/open-folder`, {
    method: "POST",
  });
}
</script>

<template>
  <div
    v-if="open"
    class="fixed inset-0 z-40 bg-slate-900/30 flex justify-end"
    @click.self="emit('close')"
  >
    <div class="w-full max-w-md bg-white h-full shadow-2xl border-l border-slate-200 flex flex-col">
      <div class="px-5 py-4 border-b border-slate-100 flex items-center justify-between">
        <div>
          <h3 class="text-sm font-semibold text-slate-900">工作区产物文件</h3>
          <p class="text-[11px] text-slate-400 truncate max-w-[260px]" :title="workDir">
            {{ workDir }}
          </p>
        </div>
        <button
          type="button"
          @click="emit('close')"
          class="p-1.5 rounded-lg text-slate-400 hover:bg-slate-100"
        >
          <X class="w-4 h-4" />
        </button>
      </div>

      <div class="px-5 py-2.5 bg-slate-50 border-b border-slate-200/70 flex gap-2">
        <button
          type="button"
          @click="openInFinder"
          class="flex-1 py-1.5 px-3 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-xs font-medium text-slate-700 flex items-center justify-center gap-1.5"
        >
          <FolderOpen class="w-3.5 h-3.5" />
          在 Finder 中打开
        </button>
        <a
          :href="buildApiUrl(`/api/tasks/${taskId}/files/download-zip`)"
          class="flex-1 py-1.5 px-3 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-medium flex items-center justify-center gap-1.5"
        >
          <Download class="w-3.5 h-3.5" />
          打包下载 ZIP
        </a>
      </div>

      <div class="flex-1 overflow-y-auto p-4 space-y-2">
        <div
          v-if="files.length === 0"
          class="py-12 text-center text-xs text-slate-400"
        >
          工作区暂无产出文件
        </div>
        <div
          v-for="f in files"
          :key="f.path"
          class="flex items-center justify-between gap-3 p-2.5 rounded-xl border border-slate-200/80 hover:border-slate-300 transition-colors"
        >
          <div class="flex items-center gap-2.5 min-w-0">
            <FileText v-if="f.category === 'paper'" class="w-4 h-4 text-blue-600 shrink-0" />
            <Image v-else-if="f.category === 'figure'" class="w-4 h-4 text-emerald-600 shrink-0" />
            <Code2 v-else-if="f.category === 'code'" class="w-4 h-4 text-purple-600 shrink-0" />
            <Database v-else class="w-4 h-4 text-slate-500 shrink-0" />
            <div class="min-w-0">
              <div class="text-xs font-medium text-slate-800 truncate">{{ f.path }}</div>
              <div class="text-[10px] text-slate-400">{{ formatSize(f.size) }}</div>
            </div>
          </div>
          <a
            :href="buildApiUrl(f.url)"
            :download="f.name"
            target="_blank"
            class="p-1.5 rounded-lg text-slate-500 hover:bg-slate-100 hover:text-blue-600 shrink-0"
            title="下载或预览"
          >
            <Download class="w-3.5 h-3.5" />
          </a>
        </div>
      </div>
    </div>
  </div>
</template>
