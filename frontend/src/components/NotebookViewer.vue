<script setup lang="ts">
import { Terminal, CheckCircle2, XCircle, Image as ImageIcon, Loader2, Ban } from "lucide-vue-next";
import { buildApiUrl, encodeRelPath } from "@/api/client";
import type { TaskEvent } from "@/types";

const props = defineProps<{
  taskId: string;
  isTaskBusy?: boolean;
  cacheKey?: number;
  cells: Array<{
    id: number;
    title: string;
    subtask: string;
    code: string;
    result?: TaskEvent;
  }>;
}>();

function figureUrl(taskId: string, relPath: string) {
  const encoded = encodeRelPath(relPath);
  const suffix = props.cacheKey ? `?v=${props.cacheKey}` : "";
  return buildApiUrl(`/api/tasks/${taskId}/files/raw/${encoded}${suffix}`);
}
</script>

<template>
  <div class="h-full overflow-y-auto p-5 space-y-4 bg-slate-50/50">
    <div
      v-if="cells.length === 0"
      class="h-64 flex flex-col items-center justify-center text-slate-400 text-xs gap-2"
    >
      <Terminal class="w-8 h-8 text-slate-300" />
      <span>进入编程求解阶段后，所有 Python 代码与运行图表将实时展示在此处</span>
    </div>

    <div
      v-for="(cell, index) in cells"
      :key="cell.id"
      class="bg-white rounded-xl border border-slate-200/80 shadow-sm overflow-hidden"
    >
      <!-- Cell 顶栏 -->
      <div class="px-4 py-2 bg-slate-50 border-b border-slate-200/70 flex items-center justify-between">
        <div class="flex items-center gap-2 min-w-0">
          <span class="font-mono text-[11px] font-semibold text-blue-600">
            In [{{ index + 1 }}]:
          </span>
          <span class="text-xs font-medium text-slate-700 truncate">
            {{ cell.title || cell.subtask }}
          </span>
        </div>

        <div class="flex items-center gap-1.5 text-[11px] shrink-0">
          <template v-if="!cell.result">
            <template v-if="isTaskBusy">
              <Loader2 class="w-3.5 h-3.5 text-blue-500 animate-spin" />
              <span class="text-blue-600">执行中...</span>
            </template>
            <template v-else>
              <Ban class="w-3.5 h-3.5 text-slate-400" />
              <span class="text-slate-500">已中断</span>
            </template>
          </template>
          <template v-else-if="cell.result.payload?.success">
            <CheckCircle2 class="w-3.5 h-3.5 text-emerald-600" />
            <span class="text-emerald-700">成功</span>
          </template>
          <template v-else>
            <XCircle class="w-3.5 h-3.5 text-rose-500" />
            <span class="text-rose-600">
              {{ isTaskBusy ? "报错（自动修复中）" : "执行出错" }}
            </span>
          </template>
        </div>
      </div>

      <!-- Python 代码块 -->
      <pre class="bg-slate-900 text-slate-100 p-4 text-xs font-mono overflow-x-auto leading-relaxed"><code>{{ cell.code }}</code></pre>

      <!-- 运行结果区 -->
      <div v-if="cell.result" class="border-t border-slate-200/70 p-4 space-y-3 bg-white">
        <pre
          v-if="cell.result.payload?.stdout"
          class="text-xs font-mono text-slate-700 bg-slate-50 rounded-lg p-3 overflow-x-auto whitespace-pre-wrap max-h-72 border border-slate-200/60"
        >{{ cell.result.payload.stdout }}</pre>

        <pre
          v-if="cell.result.payload?.stderr"
          class="text-xs font-mono text-amber-800 bg-amber-50/70 rounded-lg p-3 overflow-x-auto whitespace-pre-wrap max-h-48 border border-amber-200/70"
        >{{ cell.result.payload.stderr }}</pre>

        <pre
          v-if="cell.result.payload?.error"
          class="text-xs font-mono text-rose-700 bg-rose-50 rounded-lg p-3 overflow-x-auto whitespace-pre-wrap max-h-60 border border-rose-200"
        >{{ cell.result.payload.error }}</pre>

        <!-- 内联图片 -->
        <div
          v-if="cell.result.payload?.inline_images?.length"
          class="grid grid-cols-1 gap-3"
        >
          <img
            v-for="(b64, i) in cell.result.payload.inline_images"
            :key="i"
            :src="`data:image/png;base64,${b64}`"
            class="max-w-full rounded-lg border border-slate-200 shadow-sm mx-auto"
          />
        </div>

        <!-- 新保存或更新的高清图表 -->
        <div
          v-if="cell.result.payload?.created_files?.length"
          class="space-y-2"
        >
          <div class="text-[11px] font-medium text-slate-500 flex items-center gap-1.5">
            <ImageIcon class="w-3.5 h-3.5 text-blue-500" />
            生成/更新图表：{{ cell.result.payload.created_files.join(", ") }}
          </div>
          <div class="grid grid-cols-1 md:grid-cols-2 gap-3">
            <template v-for="fig in cell.result.payload.created_files" :key="fig">
              <img
                v-if="/\.(png|jpg|jpeg|svg)$/i.test(fig)"
                :src="figureUrl(taskId, fig)"
                :alt="fig"
                class="w-full rounded-lg border border-slate-200 shadow-sm bg-white"
              />
            </template>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
