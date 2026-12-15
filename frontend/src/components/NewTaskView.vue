<script setup lang="ts">
import { ref, watch } from "vue";
import {
  UploadCloud,
  FileSpreadsheet,
  X,
  Play,
  KeyRound,
  Sparkles,
  Loader2,
  SlidersHorizontal,
} from "lucide-vue-next";
import { useSettingsStore } from "@/stores/settings";
import { useTasksStore } from "@/stores/tasks";
import type { BuiltinExample } from "@/types";

const emit = defineEmits<{ (e: "open-settings"): void }>();

const settingsStore = useSettingsStore();
const tasksStore = useTasksStore();

const problemText = ref("");
const template = ref("cumcm");
const language = ref("zh");
const outputFormat = ref("typst_pdf");
const enableHil = ref(false);
const files = ref<File[]>([]);
const dragDepth = ref(0);
const submitting = ref(false);
const errorMsg = ref("");
const fileInputRef = ref<HTMLInputElement | null>(null);

watch(template, (tpl) => {
  if (tpl === "mcm") language.value = "en";
  else if (tpl === "cumcm" || tpl === "huashubei") language.value = "zh";
});

function addFiles(list: FileList | null) {
  if (!list) return;
  for (const f of Array.from(list)) {
    const existingIdx = files.value.findIndex((e) => e.name === f.name);
    if (existingIdx !== -1) {
      files.value[existingIdx] = f;
    } else {
      files.value.push(f);
    }
  }
}

function onFileInputChange(e: Event) {
  const input = e.target as HTMLInputElement;
  addFiles(input.files);
  // 重置 input.value，确保移除同名文件后可再次选中
  input.value = "";
}

function onDragEnter() {
  dragDepth.value += 1;
}

function onDragLeave() {
  dragDepth.value = Math.max(0, dragDepth.value - 1);
}

function onDrop(e: DragEvent) {
  dragDepth.value = 0;
  addFiles(e.dataTransfer?.files || null);
}

function removeFile(idx: number) {
  files.value.splice(idx, 1);
}

function useExample(ex: BuiltinExample) {
  problemText.value = ex.problem_text;
  template.value = ex.template;
  language.value = ex.language;
  errorMsg.value = "";
}

async function handleStart() {
  errorMsg.value = "";
  if (!settingsStore.isConfigured) {
    emit("open-settings");
    return;
  }
  if (!problemText.value.trim()) {
    errorMsg.value = "请先粘贴数学建模赛题内容，或点击下方示例题目一键填入。";
    return;
  }
  submitting.value = true;
  try {
    await tasksStore.createTask({
      problemText: problemText.value,
      template: template.value,
      language: language.value,
      outputFormat: outputFormat.value,
      enableHil: enableHil.value,
      files: files.value,
    });
  } catch (err: any) {
    errorMsg.value = err?.message || "启动任务失败";
  } finally {
    submitting.value = false;
  }
}
</script>

<template>
  <div class="flex-1 h-full flex flex-col overflow-hidden bg-slate-50/70">
    <!-- 固定不随内容滚动的顶部 macOS 窗口拖拽条 -->
    <div class="titlebar-drag h-8 w-full shrink-0" />

    <div class="flex-1 overflow-y-auto">
      <div class="max-w-4xl mx-auto px-8 pb-12 space-y-6">
        <!-- 头部标题 -->
        <div class="space-y-1.5">
          <h2 class="text-2xl font-bold text-slate-900 tracking-tight">
            新建数学建模任务
          </h2>
          <p class="text-sm text-slate-500">
            上传赛题数据并粘贴题目，多 Agent 将自动完成题意拆解、建模推导、本地 Python 求解绘图与学术论文排版，成稿后还支持继续多轮对话精修。
          </p>
        </div>

        <!-- 未配置 API 提醒横幅 -->
        <div
          v-if="!settingsStore.isConfigured"
          class="rounded-xl bg-amber-50 border border-amber-200 px-4 py-3 flex items-center justify-between gap-4"
        >
          <div class="flex items-center gap-2.5 text-sm text-amber-900">
            <KeyRound class="w-4 h-4 text-amber-600 shrink-0" />
            <span>尚未配置大模型 API Key。填入 DeepSeek / OpenAI / Claude / Qwen 或本地 Ollama 即可免费无限次使用。</span>
          </div>
          <button
            type="button"
            @click="emit('open-settings')"
            class="shrink-0 px-3.5 py-1.5 rounded-lg bg-amber-600 hover:bg-amber-700 text-white text-xs font-medium"
          >
            立即配置 API
          </button>
        </div>

        <!-- 主卡片 -->
        <div class="bg-white rounded-2xl border border-slate-200/80 shadow-sm p-6 space-y-5">
          <!-- 拖拽上传数据文件 -->
          <div>
            <label class="block text-xs font-semibold text-slate-700 mb-2">
              1. 上传赛题数据文件（可选，支持 .csv / .xlsx / .txt / .json）
            </label>
            <div
              @dragenter.prevent="onDragEnter"
              @dragover.prevent
              @dragleave.prevent="onDragLeave"
              @drop.prevent="onDrop"
              @click="fileInputRef?.click()"
              class="border-2 border-dashed rounded-xl p-5 text-center cursor-pointer transition-all"
              :class="
                dragDepth > 0
                  ? 'border-blue-500 bg-blue-50/70'
                  : 'border-slate-200 hover:border-blue-400 hover:bg-slate-50/70'
              "
            >
              <input
                ref="fileInputRef"
                type="file"
                multiple
                accept=".csv,.xlsx,.xls,.tsv,.txt,.json"
                class="hidden"
                @change="onFileInputChange"
              />
              <UploadCloud class="w-7 h-7 text-slate-400 mx-auto mb-1.5" />
              <div class="text-xs font-medium text-slate-700">
                点击选择或将多个数据文件拖拽到此处
              </div>
              <div class="text-[11px] text-slate-400 mt-0.5">
                系统会在建模前自动探查数据维度、字段与缺失率
              </div>
            </div>

            <div v-if="files.length > 0" class="flex flex-wrap gap-2 mt-3">
              <span
                v-for="(file, idx) in files"
                :key="file.name + idx"
                class="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-blue-50 text-blue-800 border border-blue-200/80 text-xs"
              >
                <FileSpreadsheet class="w-3.5 h-3.5" />
                <span>{{ file.name }}</span>
                <span class="text-[10px] text-blue-500">
                  ({{ (file.size / 1024).toFixed(1) }} KB)
                </span>
                <button
                  type="button"
                  @click="removeFile(idx)"
                  class="hover:text-rose-600 ml-0.5"
                >
                  <X class="w-3 h-3" />
                </button>
              </span>
            </div>
          </div>

          <!-- 题目输入 -->
          <div>
            <label class="block text-xs font-semibold text-slate-700 mb-2">
              2. 数学建模赛题描述
            </label>
            <textarea
              v-model="problemText"
              rows="8"
              placeholder="请粘贴完整的题目背景、已知条件和各小问要求..."
              class="w-full rounded-xl border border-slate-300 px-3.5 py-3 text-sm leading-relaxed focus:outline-none focus:ring-2 focus:ring-blue-500/30 focus:border-blue-500 resize-y"
            />
          </div>

          <!-- 偏好配置 -->
          <div class="grid grid-cols-1 md:grid-cols-3 gap-4 pt-1">
            <div>
              <label class="block text-xs font-medium text-slate-600 mb-1.5">
                竞赛论文模板
              </label>
              <select
                v-model="template"
                class="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs bg-white focus:outline-none focus:ring-2 focus:ring-blue-500/30"
              >
                <option value="cumcm">全国赛（国赛 CUMCM）</option>
                <option value="mcm">美国赛（MCM / ICM）</option>
                <option value="huashubei">华数杯</option>
                <option value="general">通用学术建模论文</option>
              </select>
            </div>

            <div>
              <label class="block text-xs font-medium text-slate-600 mb-1.5">
                论文撰写语言
              </label>
              <select
                v-model="language"
                class="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs bg-white focus:outline-none focus:ring-2 focus:ring-blue-500/30"
              >
                <option value="zh">简体中文</option>
                <option value="en">English（美赛推荐）</option>
              </select>
            </div>

            <div>
              <label class="block text-xs font-medium text-slate-600 mb-1.5">
                首选排版输出
              </label>
              <select
                v-model="outputFormat"
                class="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs bg-white focus:outline-none focus:ring-2 focus:ring-blue-500/30"
              >
                <option value="typst_pdf">Typst PDF + Word + Markdown</option>
                <option value="markdown_docx">Markdown + Word (.docx)</option>
                <option value="latex">LaTeX (.tex) + Word + Markdown</option>
              </select>
            </div>
          </div>

          <!-- HIL 开关 + 启动按钮 -->
          <div class="pt-3 border-t border-slate-100 flex flex-wrap items-center justify-between gap-4">
            <label class="inline-flex items-center gap-2 cursor-pointer text-xs text-slate-600">
              <input
                v-model="enableHil"
                type="checkbox"
                class="w-4 h-4 rounded border-slate-300 text-blue-600 focus:ring-blue-500"
              />
              <SlidersHorizontal class="w-3.5 h-3.5 text-slate-400" />
              <span>开启人机确认（建模方案完成后暂停，由我审核/微调后再跑代码）</span>
            </label>

            <button
              type="button"
              :disabled="submitting"
              @click="handleStart"
              class="px-5 py-2.5 rounded-xl bg-blue-600 hover:bg-blue-700 active:bg-blue-800 text-white text-sm font-medium shadow-sm flex items-center gap-2 disabled:opacity-60 transition-colors"
            >
              <Loader2 v-if="submitting" class="w-4 h-4 animate-spin" />
              <Play v-else class="w-4 h-4" />
              开始自动建模求解
            </button>
          </div>

          <p v-if="errorMsg" class="text-xs text-rose-600 font-medium">
            {{ errorMsg }}
          </p>
        </div>

        <!-- 内置练习示例 -->
        <div v-if="tasksStore.examples.length > 0" class="space-y-3">
          <div class="text-xs font-semibold text-slate-500 flex items-center gap-1.5">
            <Sparkles class="w-3.5 h-3.5 text-blue-500" />
            快速体验示例（点击一键填入赛题）
          </div>
          <div class="grid grid-cols-1 md:grid-cols-3 gap-3">
            <button
              v-for="ex in tasksStore.examples"
              :key="ex.id"
              type="button"
              @click="useExample(ex)"
              class="text-left p-4 rounded-xl bg-white border border-slate-200/80 hover:border-blue-400 hover:shadow-sm transition-all space-y-1.5"
            >
              <div class="text-xs font-semibold text-slate-800 line-clamp-2">
                {{ ex.title }}
              </div>
              <div class="text-[11px] text-slate-500 line-clamp-2">
                {{ ex.problem_text }}
              </div>
              <div class="pt-1 flex items-center gap-1.5 text-[10px] text-blue-600 font-medium uppercase">
                <span>{{ ex.template }}</span>
                <span>·</span>
                <span>{{ ex.language === "en" ? "English" : "中文" }}</span>
              </div>
            </button>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
