export type ApiProtocol = "openai-chat" | "openai-responses" | "anthropic";

export type TaskStatus =
  | "pending"
  | "running"
  | "waiting_hil"
  | "completed"
  | "failed"
  | "cancelled";

export interface ModelRoleConfig {
  provider_id: string;
  protocol: ApiProtocol;
  base_url: string;
  api_key: string;
  model: string;
  max_tokens: number;
  context_window: number;
  temperature: number;
}

export interface AppApiSettings {
  mode: "simple" | "advanced";
  default_model: ModelRoleConfig;
  coordinator: ModelRoleConfig;
  modeler: ModelRoleConfig;
  coder: ModelRoleConfig;
  writer: ModelRoleConfig;
  enable_openalex: boolean;
  openalex_email: string;
  max_code_retries: number;
  max_code_turns: number;
}

export interface ProviderPreset {
  id: string;
  name: string;
  protocol: ApiProtocol;
  base_url: string;
  default_model: string;
  suggested_models: string[];
  requires_api_key: boolean;
  doc_url: string;
  note: string;
}

export interface TestConnectionResponse {
  ok: boolean;
  message: string;
  latency_ms?: number | null;
  model_reply?: string | null;
}

export interface EnvItemStatus {
  name: string;
  available: boolean;
  version: string;
  detail: string;
  required: boolean;
}

export interface EnvDoctorResponse {
  os_name: string;
  python_executable: string;
  data_dir: string;
  items: EnvItemStatus[];
}

export interface TaskSummary {
  task_id: string;
  title: string;
  status: TaskStatus;
  stage: string;
  template: string;
  language: string;
  output_format: string;
  prompt_tokens: number;
  completion_tokens: number;
  created_at: string;
  updated_at: string;
  error_message?: string | null;
}

export interface TaskDetail extends TaskSummary {
  problem_text: string;
  work_dir: string;
  enable_hil: boolean;
  plan_json?: Record<string, any> | null;
  modeling_json?: Record<string, any> | null;
  verify_report?: VerifyReport | null;
  paper_markdown: string;
}

export interface VerifyReport {
  passed: boolean;
  word_count: number;
  referenced_figures: number;
  generated_figures: number;
  pdf_compiled: boolean;
  artifacts: string[];
  issues: string[];
  warnings: string[];
}

export interface TaskEvent {
  id?: number;
  task_id: string;
  event_type: string;
  agent: string;
  stage: string;
  title: string;
  content: string;
  payload: Record<string, any>;
  created_at: string;
}

export interface WorkspaceFile {
  name: string;
  path: string;
  size: number;
  category: "paper" | "figure" | "code" | "data";
  url: string;
}

export interface BuiltinExample {
  id: string;
  title: string;
  template: string;
  language: string;
  problem_text: string;
}

declare global {
  interface Window {
    mathmodelDesktop?: {
      isElectron: boolean;
      platform: string;
      getBackendUrl: () => Promise<string>;
      revealInFinder: (dirPath: string) => Promise<void>;
      openExternal: (url: string) => Promise<void>;
    };
  }
}
