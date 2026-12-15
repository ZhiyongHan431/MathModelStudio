<script setup lang="ts">
import { ref, watch, onBeforeUnmount } from "vue";
import {
  X,
  Eye,
  EyeOff,
  CheckCircle2,
  XCircle,
  Loader2,
  Sparkles,
  ShieldCheck,
} from "lucide-vue-next";
import { useSettingsStore } from "@/stores/settings";
import type { AppApiSettings, ModelRoleConfig, TestConnectionResponse } from "@/types";

const props = defineProps<{ open: boolean }>();
const emit = defineEmits<{ (e: "close"): void }>();

const settingsStore = useSettingsStore();
const draft = ref<AppApiSettings>(
  JSON.parse(JSON.stringify(settingsStore.settings))
);
const activeRoleTab = ref<"coordinator" | "modeler" | "coder" | "writer">(
  "coordinator"
);
const showKey = ref(false);
const testing = ref(false);
const testResult = ref<TestConnectionResponse | null>(null);
const saveFeedback = ref("");
const saveError = ref("");
let closeTimer: number | null = null;

function clearCloseTimer() {
  if (closeTimer !== null) {
    window.clearTimeout(closeTimer);
    closeTimer = null;
  }
}

watch(
  () => props.open,
  (isOpen) => {
    clearCloseTimer();
    if (isOpen) {
      draft.value = JSON.parse(JSON.stringify(settingsStore.settings));
      showKey.value = false;
      testResult.value = null;
      saveFeedback.value = "";
      saveError.value = "";
    }
  }
);

onBeforeUnmount(clearCloseTimer);

function currentRoleConfig(): ModelRoleConfig {
  if (draft.value.mode === "simple") {
    return draft.value.default_model;
  }
  return draft.value[activeRoleTab.value];
}

function switchMode(nextMode: "simple" | "advanced") {
  if (nextMode === "advanced" && draft.value.mode === "simple") {
    // 切换到进阶模式时，将当前极简模式已填写的配置同步给尚未填写的角色，避免配置丢失
    const base = draft.value.default_model;
    for (const key of ["coordinator", "modeler", "coder", "writer"] as const) {
      if (!draft.value[key].api_key.trim() && base.api_key.trim()) {
        draft.value[key] = JSON.parse(JSON.stringify(base));
      }
    }
  }
  draft.value.mode = nextMode;
  testResult.value = null;
  saveError.value = "";
}

function applyPreset(presetId: string) {
  const preset = settingsStore.presets.find((p) => p.id === presetId);
  if (!preset) return;
  const target = currentRoleConfig();
  const prevProvider = target.provider_id;
  target.provider_id = preset.id;
  target.protocol = preset.protocol;
  if (preset.id === "custom") {
    if (prevProvider !== "custom") {
      target.base_url = "";
      target.model = "";
    }
  } else {
    target.base_url = preset.base_url;
    target.model = preset.default_model;
  }
  if (prevProvider !== preset.id && !preset.requires_api_key) {
    target.api_key = "";
  }
  testResult.value = null;
  saveError.value = "";
}

function activePreset() {
  const id = currentRoleConfig().provider_id;
  return settingsStore.presets.find((p) => p.id === id);
}

async function handleTest() {
  testing.value = true;
  testResult.value = null;
  try {
    const cfg = currentRoleConfig();
    testResult.value = await settingsStore.testConnection({
      protocol: cfg.protocol,
      base_url: cfg.base_url,
      api_key: cfg.api_key,
      model: cfg.model,
    });
  } catch (err: any) {
    testResult.value = { ok: false, message: err?.message || "测试异常" };
  } finally {
    testing.value = false;
  }
}

async function handleSave() {
  saveError.value = "";
  saveFeedback.value = "";
  if (draft.value.mode === "simple") {
    const base = JSON.parse(JSON.stringify(draft.value.default_model));
    draft.value.coordinator = { ...base };
    draft.value.modeler = { ...base };
    draft.value.coder = { ...base };
    draft.value.writer = { ...base };
  }
  try {
    await settingsStore.saveSettings(draft.value);
    saveFeedback.value = "已保存到本机数据库";
    clearCloseTimer();
    closeTimer = window.setTimeout(() => {
      emit("close");
    }, 450);
  } catch (err: any) {
    saveError.value = err?.message || "保存配置失败";
  }
}

const roleLabels: Array<{
  key: "coordinator" | "modeler" | "coder" | "writer";
  label: string;
  desc: string;
}> = [
  { key: "coordinator", label: "拆题规划", desc: "题意解析" },
  { key: "modeler", label: "数学建模", desc: "推荐推理模型" },
  { key: "coder", label: "编程求解", desc: "推荐代码模型" },
  { key: "writer", label: "论文撰写", desc: "推荐长文模型" },
];
</script>

<template>
  <div
    v-if="open"
    class="titlebar-no-drag fixed inset-0 z-50 bg-slate-900/40 backdrop-blur-[2px] flex items-center justify-center p-4"
    @click.self="emit('close')"
  >
    <div
      class="bg-white rounded-2xl shadow-2xl border border-slate-200 w-full max-w-2xl max-h-[90vh] flex flex-col overflow-hidden"
    >
      <!-- 标题栏 -->
      <div class="px-6 py-4 border-b border-slate-100 flex items-center justify-between">
        <div>
          <h2 class="text-base font-semibold text-slate-900">大模型 API 直连配置</h2>
          <p class="text-xs text-slate-500 mt-0.5 flex items-center gap-1">
            <ShieldCheck class="w-3.5 h-3.5 text-emerald-600" />
            无积分扣费 · 直接请求你填写的大模型厂商接口 · 配置仅保存在本机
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

      <!-- 主体配置 -->
      <div class="flex-1 overflow-y-auto px-6 py-5 space-y-5">
        <!-- 模式切换 -->
        <div class="flex items-center justify-between bg-slate-50 p-1.5 rounded-xl border border-slate-200/80">
          <button
            type="button"
            @click="switchMode('simple')"
            class="flex-1 py-2 px-3 rounded-lg text-xs font-medium transition-all"
            :class="
              draft.mode === 'simple'
                ? 'bg-white shadow-sm text-blue-700 ring-1 ring-slate-200'
                : 'text-slate-600 hover:text-slate-900'
            "
          >
            极简模式（1 个 API Key 全流程通用）
          </button>
          <button
            type="button"
            @click="switchMode('advanced')"
            class="flex-1 py-2 px-3 rounded-lg text-xs font-medium transition-all"
            :class="
              draft.mode === 'advanced'
                ? 'bg-white shadow-sm text-blue-700 ring-1 ring-slate-200'
                : 'text-slate-600 hover:text-slate-900'
            "
          >
            进阶模式（按角色分配不同模型）
          </button>
        </div>

        <!-- 进阶角色标签 -->
        <div v-if="draft.mode === 'advanced'" class="grid grid-cols-4 gap-2">
          <button
            v-for="r in roleLabels"
            :key="r.key"
            type="button"
            @click="activeRoleTab = r.key; testResult = null"
            class="p-2 rounded-xl border text-left transition-all"
            :class="
              activeRoleTab === r.key
                ? 'border-blue-500 bg-blue-50/70 text-blue-900'
                : 'border-slate-200 hover:border-slate-300 text-slate-700'
            "
          >
            <div class="text-xs font-semibold">{{ r.label }}</div>
            <div class="text-[10px] text-slate-500 truncate mt-0.5">
              {{ draft[r.key].model || r.desc }}
            </div>
          </button>
        </div>

        <!-- 厂商预设选择 -->
        <div class="grid grid-cols-2 gap-4">
          <div>
            <label class="block text-xs font-medium text-slate-700 mb-1.5">
              大模型厂商预设
            </label>
            <select
              :value="currentRoleConfig().provider_id"
              @change="applyPreset(($event.target as HTMLSelectElement).value)"
              class="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm bg-white focus:outline-none focus:ring-2 focus:ring-blue-500/30 focus:border-blue-500"
            >
              <option
                v-for="p in settingsStore.presets"
                :key="p.id"
                :value="p.id"
              >
                {{ p.name }}
              </option>
            </select>
          </div>

          <div>
            <label class="block text-xs font-medium text-slate-700 mb-1.5">
              API 协议类型
            </label>
            <select
              v-model="currentRoleConfig().protocol"
              class="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm bg-white focus:outline-none focus:ring-2 focus:ring-blue-500/30 focus:border-blue-500"
            >
              <option value="openai-chat">OpenAI Chat 兼容协议（最通用）</option>
              <option value="openai-responses">OpenAI Responses 协议</option>
              <option value="anthropic">Anthropic Messages 原生协议</option>
            </select>
          </div>
        </div>

        <p
          v-if="activePreset()?.note"
          class="text-xs text-slate-500 bg-slate-50 border border-slate-200/70 rounded-lg px-3 py-2 flex items-center gap-1.5"
        >
          <Sparkles class="w-3.5 h-3.5 text-blue-500 shrink-0" />
          {{ activePreset()?.note }}
        </p>

        <!-- Base URL -->
        <div>
          <label class="block text-xs font-medium text-slate-700 mb-1.5">
            API Base URL
          </label>
          <input
            v-model="currentRoleConfig().base_url"
            type="text"
            placeholder="https://dashscope.aliyuncs.com/compatible-mode/v1"
            class="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm font-mono focus:outline-none focus:ring-2 focus:ring-blue-500/30 focus:border-blue-500"
          />
        </div>

        <!-- API Key -->
        <div>
          <label class="block text-xs font-medium text-slate-700 mb-1.5">
            API Key
            <span
              v-if="activePreset() && !activePreset()!.requires_api_key"
              class="text-slate-400 font-normal ml-1"
            >
              （本地服务可留空）
            </span>
          </label>
          <div class="relative">
            <input
              v-model="currentRoleConfig().api_key"
              :type="showKey ? 'text' : 'password'"
              placeholder="sk-..."
              class="w-full rounded-lg border border-slate-300 pl-3 pr-10 py-2 text-sm font-mono focus:outline-none focus:ring-2 focus:ring-blue-500/30 focus:border-blue-500"
            />
            <button
              type="button"
              @click="showKey = !showKey"
              class="absolute right-2.5 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-600"
            >
              <EyeOff v-if="showKey" class="w-4 h-4" />
              <Eye v-else class="w-4 h-4" />
            </button>
          </div>
        </div>

        <!-- Model Name + 快捷推荐 -->
        <div>
          <label class="block text-xs font-medium text-slate-700 mb-1.5">
            模型名称（Model ID）
          </label>
          <input
            v-model="currentRoleConfig().model"
            type="text"
            placeholder="deepseek-v4-pro / qwen-plus / gpt-4o / claude-sonnet-4-20250514"
            class="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm font-mono focus:outline-none focus:ring-2 focus:ring-blue-500/30 focus:border-blue-500"
          />
          <div
            v-if="activePreset()?.suggested_models?.length"
            class="flex flex-wrap gap-1.5 mt-2"
          >
            <button
              v-for="m in activePreset()!.suggested_models"
              :key="m"
              type="button"
              @click="currentRoleConfig().model = m"
              class="text-[11px] px-2 py-0.5 rounded-md border transition-colors font-mono"
              :class="
                currentRoleConfig().model === m
                  ? 'bg-blue-50 border-blue-300 text-blue-700'
                  : 'bg-slate-50 border-slate-200 text-slate-600 hover:bg-slate-100'
              "
            >
              {{ m }}
            </button>
          </div>
        </div>

        <!-- 测试连接结果 -->
        <div
          v-if="testResult"
          class="rounded-xl px-3.5 py-2.5 text-xs flex items-center gap-2 border"
          :class="
            testResult.ok
              ? 'bg-emerald-50 border-emerald-200 text-emerald-800'
              : 'bg-rose-50 border-rose-200 text-rose-800'
          "
        >
          <CheckCircle2 v-if="testResult.ok" class="w-4 h-4 shrink-0" />
          <XCircle v-else class="w-4 h-4 shrink-0" />
          <span>{{ testResult.message }}</span>
        </div>

        <!-- 可选扩展参数 -->
        <div class="pt-3 border-t border-slate-100 space-y-3">
          <div class="flex items-center justify-between">
            <div>
              <div class="text-xs font-medium text-slate-700">
                启用 OpenAlex 真实学术文献检索（可选）
              </div>
              <div class="text-[11px] text-slate-400">
                关闭状态下不影响任何建模流程，开启后写作阶段可联网查文献
              </div>
            </div>
            <input
              v-model="draft.enable_openalex"
              type="checkbox"
              class="w-4 h-4 rounded border-slate-300 text-blue-600 focus:ring-blue-500"
            />
          </div>
          <div v-if="draft.enable_openalex">
            <input
              v-model="draft.openalex_email"
              type="email"
              placeholder="可选：填写邮箱以获得 OpenAlex 更高查询速率"
              class="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-xs focus:outline-none focus:ring-2 focus:ring-blue-500/30"
            />
          </div>
        </div>
      </div>

      <!-- 底部操作栏 -->
      <div class="px-6 py-3.5 bg-slate-50 border-t border-slate-200/80 flex items-center justify-between gap-3">
        <button
          type="button"
          :disabled="testing"
          @click="handleTest"
          class="px-3.5 py-2 rounded-lg text-xs font-medium border border-slate-300 bg-white hover:bg-slate-50 text-slate-700 flex items-center gap-1.5 disabled:opacity-60"
        >
          <Loader2 v-if="testing" class="w-3.5 h-3.5 animate-spin" />
          测试当前 API 连通性
        </button>

        <div class="flex items-center gap-3">
          <span v-if="saveError" class="text-xs text-rose-600 font-medium">
            {{ saveError }}
          </span>
          <span v-else-if="saveFeedback" class="text-xs text-emerald-600 font-medium">
            {{ saveFeedback }}
          </span>
          <button
            type="button"
            @click="emit('close')"
            class="px-3.5 py-2 rounded-lg text-xs font-medium text-slate-600 hover:bg-slate-200/60"
          >
            取消
          </button>
          <button
            type="button"
            :disabled="settingsStore.saving"
            @click="handleSave"
            class="px-4 py-2 rounded-lg text-xs font-medium bg-blue-600 hover:bg-blue-700 text-white shadow-sm disabled:opacity-60"
          >
            保存配置
          </button>
        </div>
      </div>
    </div>
  </div>
</template>
