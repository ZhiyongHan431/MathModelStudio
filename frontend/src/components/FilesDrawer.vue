<script setup lang="ts">
import { ref } from "vue";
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
const folderNotice = ref("");

function formatSize(bytes: number) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(2)} MB`;
}

function downloadHref(file: WorkspaceFile) {
  const sep = file.url.includes("?") ? "&" : "?";
  return buildApiUrl(`${file.url}${sep}download=1`);
}

async function openInFinder() {
  folderNotice.value = "";
  try {
    if (window.mathmodelDesktop?.revealInFinder) {
      await window.mathmodelDesktop.revealInFinder(props.workDir);
      return;
    }
    const res = await apiRequest<{ ok: boolean; message?: string }>(
      `/api/tasks/${props.taskId}/files/open-folder`,
      { method: "POST" }
    );
    if (!res.ok) {
      folderNotice.value = res.message || "无法自动打开目录，请手动前往上方路径查看";
    }
  } catch (err: any) {
    folderNotice.value = err?.message || "打开目录失败";
  }
}
</script>

<template>
  <div
    v-if="open"
    class="titlebar-no-drag fixed inset-0 z-40 bg-slate-900/30 flex justify-end"
    @click.self="emit('close')"
  >
    <div class="w-full max-w-md bg-white h-full shadow-2xl border-l border-slate-200 flex flex-col">
      <!-- 顶部留足 macOS 标题栏安全高度，防止关闭按钮与窗口拖拽区重叠 -->
      <div class="pt-8 px-5 pb-4 border-b border-slate-100 flex items-center justify-between">
        <div>
          <h3 class="text-sm font-semibold text-slate-900">工作区产物文件</h3>
          <p class="text-[11px] text-slate-400 truncate max-w-[260px]" :title="workDir">
            {{ workDir }}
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

      <div class="px-5 py-2.5 bg-slate-50 border-b border-slate-200/70 space-y-2">
        <div class="flex gap-2">
          <button
            type="button"
            @click="openInFinder"
            class="flex-1 py-1.5 px-3 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-xs font-medium text-slate-700 flex items-center justify-center gap-1.5"
          >
            <FolderOpen class="w-3.5 h-3.5" />
            打开本地目录
          </button>
          <a
            :href="buildApiUrl(`/api/tasks/${taskId}/files/download-zip`)"
            :download="`mathmodel_${taskId}.zip`"
            class="flex-1 py-1.5 px-3 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-medium flex items-center justify-center gap-1.5"
          >
            <Download class="w-3.5 h-3.5" />
            打包下载 ZIP
          </a>
        </div>
        <p v-if="folderNotice" class="text-[11px] text-amber-700">
          {{ folderNotice }}
        </p>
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
            :href="downloadHref(f)"
            :download="f.name"
            class="p-1.5 rounded-lg text-slate-500 hover:bg-slate-100 hover:text-blue-600 shrink-0"
            title="下载文件"
          >
            <Download class="w-3.5 h-3.5" />
          </a>
        </div>
      </div>
    </div>
  </div>
</template>
