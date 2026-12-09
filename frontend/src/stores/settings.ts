import { defineStore } from "pinia";
import { ref, computed } from "vue";
import { apiRequest } from "@/api/client";
import type {
  AppApiSettings,
  EnvDoctorResponse,
  ModelRoleConfig,
  ProviderPreset,
  TestConnectionResponse,
} from "@/types";

function defaultRole(): ModelRoleConfig {
  return {
    provider_id: "deepseek",
    protocol: "openai-chat",
    base_url: "https://api.deepseek.com/v1",
    api_key: "",
    model: "deepseek-chat",
    max_tokens: 8192,
    context_window: 128000,
    temperature: 0.2,
  };
}

export const useSettingsStore = defineStore("settings", () => {
  const presets = ref<ProviderPreset[]>([]);
  const envDoctor = ref<EnvDoctorResponse | null>(null);
  const loaded = ref(false);
  const saving = ref(false);

  const settings = ref<AppApiSettings>({
    mode: "simple",
    default_model: defaultRole(),
    coordinator: defaultRole(),
    modeler: defaultRole(),
    coder: defaultRole(),
    writer: defaultRole(),
    enable_openalex: false,
    openalex_email: "",
    max_code_retries: 5,
    max_code_turns: 20,
  });

  const isConfigured = computed(() => {
    const cfg =
      settings.value.mode === "simple"
        ? settings.value.default_model
        : settings.value.coordinator;
    if (!cfg.model.trim()) return false;
    const isLocal =
      cfg.base_url.includes("localhost") || cfg.base_url.includes("127.0.0.1");
    return isLocal || cfg.api_key.trim().length > 0;
  });

  const activeModelSummary = computed(() => {
    if (settings.value.mode === "simple") {
      return settings.value.default_model.model || "未配置模型";
    }
    return `分角色 (${settings.value.coder.model || settings.value.default_model.model})`;
  });

  async function loadAll() {
    const [presetList, saved] = await Promise.all([
      apiRequest<ProviderPreset[]>("/api/providers"),
      apiRequest<AppApiSettings>("/api/settings"),
    ]);
    presets.value = presetList;
    settings.value = saved;
    loaded.value = true;
  }

  async function saveSettings(next: AppApiSettings) {
    saving.value = true;
    try {
      const saved = await apiRequest<AppApiSettings>("/api/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(next),
      });
      settings.value = saved;
    } finally {
      saving.value = false;
    }
  }

  async function testConnection(
    cfg: Pick<ModelRoleConfig, "protocol" | "base_url" | "api_key" | "model">
  ): Promise<TestConnectionResponse> {
    return await apiRequest<TestConnectionResponse>(
      "/api/settings/test-connection",
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(cfg),
      }
    );
  }

  async function refreshEnvDoctor() {
    envDoctor.value = await apiRequest<EnvDoctorResponse>("/api/env-doctor");
  }

  return {
    presets,
    settings,
    envDoctor,
    loaded,
    saving,
    isConfigured,
    activeModelSummary,
    loadAll,
    saveSettings,
    testConnection,
    refreshEnvDoctor,
  };
});
