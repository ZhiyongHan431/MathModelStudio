<script setup lang="ts">
import { computed } from "vue";
import { FileText, Download, CheckCircle2, AlertTriangle } from "lucide-vue-next";
import { renderPaperMarkdown } from "@/utils/markdown";
import { buildApiUrl } from "@/api/client";
import type { VerifyReport, WorkspaceFile } from "@/types";

const props = defineProps<{
  taskId: string;
  markdown: string;
  files: WorkspaceFile[];
  verifyReport?: VerifyReport | null;
  cacheKey?: number;
}>();

const renderedHtml = computed(() =>
  renderPaperMarkdown(props.markdown, props.taskId, props.cacheKey)
);

const paperExports = computed(() =>
  props.files.filter((f) =>
    ["paper.pdf", "paper.docx", "paper.md", "paper.typ", "paper.tex", "notebook.ipynb"].includes(
      f.name
    )
  )
);

function downloadHref(file: WorkspaceFile) {
  const sep = file.url.includes("?") ? "&" : "?";
  return buildApiUrl(`${file.url}${sep}download=1`);
}

function handleArticleClick(e: MouseEvent) {
  const anchor = (e.target as HTMLElement | null)?.closest("a");
  if (!anchor) return;
  const href = anchor.getAttribute("href") || "";
  if (/^https?:\/\//i.test(href)) {
    e.preventDefault();
    if (window.mathmodelDesktop?.openExternal) {
      window.mathmodelDesktop.openExternal(href);
    } else {
      window.open(href, "_blank", "noopener,noreferrer");
    }
  }
}
</script>

<template>
  <div class="h-full flex flex-col bg-white">
    <!-- 导出快捷栏（不使用 target=_blank，避免 Electron 弹出空白孤立窗口） -->
    <div
      v-if="paperExports.length > 0"
      class="px-5 py-2.5 bg-slate-50 border-b border-slate-200/80 flex flex-wrap items-center justify-between gap-2"
    >
      <span class="text-xs font-medium text-slate-600">可下载成稿：</span>
      <div class="flex flex-wrap gap-1.5">
        <a
          v-for="file in paperExports"
          :key="file.path"
          :href="downloadHref(file)"
          :download="file.name"
          class="inline-flex items-center gap-1 px-2.5 py-1 rounded-md text-xs font-medium border transition-colors"
          :class="
            file.name === 'paper.pdf'
              ? 'bg-blue-600 text-white border-blue-600 hover:bg-blue-700'
              : 'bg-white text-slate-700 border-slate-200 hover:bg-slate-100'
          "
        >
          <Download class="w-3 h-3" />
          {{ file.name }}
        </a>
      </div>
    </div>

    <!-- 自动验收摘要条 -->
    <div
      v-if="verifyReport"
      class="px-5 py-2.5 border-b text-xs flex flex-wrap items-center justify-between gap-2"
      :class="
        verifyReport.passed
          ? 'bg-emerald-50/70 border-emerald-200 text-emerald-900'
          : 'bg-amber-50/70 border-amber-200 text-amber-900'
      "
    >
      <div class="flex items-center gap-2 font-medium">
        <CheckCircle2 v-if="verifyReport.passed" class="w-4 h-4 text-emerald-600" />
        <AlertTriangle v-else class="w-4 h-4 text-amber-600" />
        <span>
          自动验收{{ verifyReport.passed ? "通过" : "提示关注" }} · 约 {{ verifyReport.word_count }} 字 ·
          插入图表 {{ verifyReport.referenced_figures }}/{{ verifyReport.generated_figures }} 张
        </span>
      </div>
      <div v-if="verifyReport.warnings.length || verifyReport.issues.length" class="text-[11px] opacity-80">
        {{ [...verifyReport.issues, ...verifyReport.warnings].join("；") }}
      </div>
    </div>

    <!-- 论文正文渲染 -->
    <div class="flex-1 overflow-y-auto px-8 py-6">
      <div
        v-if="!markdown"
        class="h-64 flex flex-col items-center justify-center text-slate-400 text-xs gap-2"
      >
        <FileText class="w-8 h-8 text-slate-300" />
        <span>进入论文撰写阶段后，包含 LaTeX 公式与高清图表的正文将在此实时呈现</span>
      </div>
      <article
        v-else
        class="prose-paper max-w-3xl mx-auto"
        @click="handleArticleClick"
        v-html="renderedHtml"
      />
    </div>
  </div>
</template>
