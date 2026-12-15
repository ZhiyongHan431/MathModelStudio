<script setup lang="ts">
import { ref, onMounted } from "vue";
import { Loader2, AlertTriangle } from "lucide-vue-next";
import { initBackendUrl } from "@/api/client";
import { useSettingsStore } from "@/stores/settings";
import { useTasksStore } from "@/stores/tasks";
import Sidebar from "@/components/Sidebar.vue";
import NewTaskView from "@/components/NewTaskView.vue";
import TaskWorkspace from "@/components/TaskWorkspace.vue";
import ApiSettingsModal from "@/components/ApiSettingsModal.vue";
import EnvDoctorModal from "@/components/EnvDoctorModal.vue";
import DataBackupModal from "@/components/DataBackupModal.vue";

const settingsStore = useSettingsStore();
const tasksStore = useTasksStore();

const ready = ref(false);
const bootError = ref("");
const settingsOpen = ref(false);
const doctorOpen = ref(false);
const backupOpen = ref(false);

async function boot() {
  bootError.value = "";
  try {
    await initBackendUrl();
    await Promise.all([
      settingsStore.loadAll(),
      tasksStore.loadTasks(),
      tasksStore.loadExamples(),
    ]);
    ready.value = true;
  } catch (err: any) {
    bootError.value =
      err?.message || "无法连接本地后端服务，请确认 Python 后端已启动。";
  }
}

onMounted(() => {
  boot();
});
</script>

<template>
  <div class="h-screen w-screen overflow-hidden flex bg-slate-50 text-slate-900">
    <!-- 启动加载 / 连接异常态（保留顶部 macOS 窗口拖拽区） -->
    <div v-if="!ready" class="flex-1 flex flex-col">
      <div class="titlebar-drag h-9 w-full shrink-0" />
      <div class="flex-1 flex flex-col items-center justify-center p-6 text-center space-y-3">
        <template v-if="!bootError">
          <Loader2 class="w-7 h-7 text-blue-600 animate-spin" />
          <div class="text-sm font-medium text-slate-700">
            正在连接本地 MathModel Studio 引擎...
          </div>
        </template>
        <template v-else>
          <AlertTriangle class="w-8 h-8 text-amber-500" />
          <div class="text-sm font-semibold text-slate-800">后端引擎尚未就绪</div>
          <p class="text-xs text-slate-500 max-w-md">{{ bootError }}</p>
          <button
            type="button"
            @click="boot"
            class="px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-medium"
          >
            重试连接
          </button>
        </template>
      </div>
    </div>

    <!-- 主界面：TaskWorkspace 绑定 task_id 作为 key，彻底隔离任务间局部组件状态 -->
    <template v-else>
      <Sidebar
        @open-settings="settingsOpen = true"
        @open-doctor="doctorOpen = true"
        @open-backup="backupOpen = true"
      />

      <TaskWorkspace
        v-if="tasksStore.activeTask"
        :key="tasksStore.activeTask.task_id"
      />
      <NewTaskView v-else @open-settings="settingsOpen = true" />

      <ApiSettingsModal
        :open="settingsOpen"
        @close="settingsOpen = false"
      />
      <EnvDoctorModal
        :open="doctorOpen"
        @close="doctorOpen = false"
      />
      <DataBackupModal
        :open="backupOpen"
        @close="backupOpen = false"
      />
    </template>
  </div>
</template>
