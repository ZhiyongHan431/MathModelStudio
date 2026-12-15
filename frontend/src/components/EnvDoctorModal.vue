<script setup lang="ts">
import { ref, watch } from "vue";
import { X, CheckCircle2, AlertTriangle, RefreshCw, Terminal, Loader2 } from "lucide-vue-next";
import { useSettingsStore } from "@/stores/settings";

const props = defineProps<{ open: boolean }>();
const emit = defineEmits<{ (e: "close"): void }>();

const settingsStore = useSettingsStore();
const loading = ref(false);
const errorMsg = ref("");

async function runCheck() {
  loading.value = true;
  errorMsg.value = "";
  try {
    await settingsStore.refreshEnvDoctor();
  } catch (err: any) {
    errorMsg.value = err?.message || "检测本地环境失败";
  } finally {
    loading.value = false;
  }
}

watch(
  () => props.open,
  (isOpen) => {
    if (isOpen) runCheck();
  }
);
</script>

<template>
  <div
    v-if="open"
    class="titlebar-no-drag fixed inset-0 z-50 bg-slate-900/40 backdrop-blur-[2px] flex items-center justify-center p-4"
    @click.self="emit('close')"
  >
    <div
      class="bg-white rounded-2xl shadow-2xl border border-slate-200 w-full max-w-xl max-h-[85vh] flex flex-col overflow-hidden"
    >
      <div class="px-6 py-4 border-b border-slate-100 flex items-center justify-between">
        <div>
          <h2 class="text-base font-semibold text-slate-900">本地运行环境体检</h2>
          <p class="text-xs text-slate-500 mt-0.5">
            检查 Python 科学计算沙盒与 PDF 排版工具链状态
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

      <div class="flex-1 overflow-y-auto px-6 py-4 space-y-4">
        <div v-if="errorMsg" class="rounded-xl bg-rose-50 border border-rose-200 p-3 text-xs text-rose-700">
          {{ errorMsg }}
        </div>

        <div
          v-if="settingsStore.envDoctor"
          class="bg-slate-50 rounded-xl p-3.5 border border-slate-200/70 text-xs space-y-1 font-mono text-slate-600"
        >
          <div>系统：{{ settingsStore.envDoctor.os_name }}</div>
          <div class="truncate">Python：{{ settingsStore.envDoctor.python_executable }}</div>
          <div class="truncate">数据目录：{{ settingsStore.envDoctor.data_dir }}</div>
        </div>

        <div v-if="loading && !settingsStore.envDoctor" class="py-10 flex justify-center">
          <Loader2 class="w-6 h-6 text-blue-600 animate-spin" />
        </div>

        <div class="space-y-2">
          <div
            v-for="item in settingsStore.envDoctor?.items || []"
            :key="item.name"
            class="flex items-start justify-between gap-3 p-3 rounded-xl border"
            :class="
              item.available
                ? 'border-slate-200/80 bg-white'
                : item.required
                  ? 'border-rose-200 bg-rose-50/50'
                  : 'border-amber-200/80 bg-amber-50/40'
            "
          >
            <div class="flex items-start gap-2.5 min-w-0">
              <CheckCircle2
                v-if="item.available"
                class="w-4 h-4 text-emerald-600 mt-0.5 shrink-0"
              />
              <AlertTriangle
                v-else
                class="w-4 h-4 mt-0.5 shrink-0"
                :class="item.required ? 'text-rose-500' : 'text-amber-500'"
              />
              <div class="min-w-0">
                <div class="text-xs font-medium text-slate-800 flex items-center gap-2">
                  <span>{{ item.name }}</span>
                  <span
                    v-if="!item.required"
                    class="text-[10px] px-1.5 py-0.5 rounded bg-slate-100 text-slate-500"
                  >
                    可选
                  </span>
                </div>
                <div v-if="item.detail" class="text-[11px] text-slate-500 mt-0.5 break-all">
                  {{ item.detail }}
                </div>
              </div>
            </div>
            <span
              v-if="item.version"
              class="text-[11px] font-mono text-slate-500 shrink-0"
            >
              v{{ item.version }}
            </span>
          </div>
        </div>

        <div class="rounded-xl bg-blue-50/70 border border-blue-200/70 p-3.5 text-xs text-blue-900 space-y-1">
          <div class="font-semibold flex items-center gap-1.5">
            <Terminal class="w-3.5 h-3.5" />
            桌面版已内置 uv 与 Typst；如需手动安装本地 PDF 编译工具：
          </div>
          <code class="block bg-white/80 rounded px-2.5 py-1.5 font-mono text-[11px] text-slate-800">
            macOS: brew install typst &nbsp;|&nbsp; Windows: winget install Typst.Typst
          </code>
        </div>
      </div>

      <div class="px-6 py-3 bg-slate-50 border-t border-slate-200/80 flex justify-between">
        <button
          type="button"
          :disabled="loading"
          @click="runCheck"
          class="px-3 py-1.5 rounded-lg text-xs font-medium border border-slate-300 bg-white hover:bg-slate-50 flex items-center gap-1.5 disabled:opacity-60"
        >
          <RefreshCw class="w-3.5 h-3.5" :class="{ 'animate-spin': loading }" />
          重新检测
        </button>
        <button
          type="button"
          @click="emit('close')"
          class="px-4 py-1.5 rounded-lg text-xs font-medium bg-slate-900 text-white hover:bg-slate-800"
        >
          关闭
        </button>
      </div>
    </div>
  </div>
</template>
