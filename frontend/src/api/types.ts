/** Espejo manual de los schemas de la API (§6, `backend/src/copiloto/api/schemas.py`). */

export type WorkspaceTemplate = "comercial" | "salud" | "generica";
export type Confidentiality = "public" | "internal" | "confidential";
export type DocumentStatus = "pending" | "processing" | "ready" | "failed";
export type AnswerStatus = "ok" | "abstained" | "budget_exhausted";

export interface ApiErrorBody {
  error: { code: string; message: string };
}

export interface Role {
  key: string;
  label: string;
  rank: number;
  can_manage_kb: boolean;
  color: string;
}

export interface SuggestedQuestion {
  role: string;
  tag: string;
  text: string;
}

export interface Workspace {
  id: string;
  slug: string;
  name: string;
  description: string;
  industry: string;
  accent_color: string;
  is_demo: boolean;
  roles: Role[];
  suggested_questions: SuggestedQuestion[];
}

export interface WorkspaceCreate {
  name: string;
  description: string;
  template: WorkspaceTemplate;
}

export interface KbDocument {
  id: string;
  slug: string;
  title: string;
  category: string;
  confidentiality: Confidentiality;
  status: DocumentStatus;
  source_filename: string;
  mime_type: string;
  page_count: number | null;
  chunk_count: number;
  summary: string;
  created_at: string;
  updated_at: string;
  /** `null` si el rol no administra la base de conocimiento. */
  allowed_roles: string[] | null;
  error: string | null;
}

export interface DocumentUpload {
  file: File;
  title?: string;
  category: string;
  allowed_roles: string[];
  confidentiality: Confidentiality;
}

export interface DocumentPatch {
  category?: string;
  allowed_roles?: string[];
  confidentiality?: Confidentiality;
}

export interface ViewChunk {
  id: number;
  index: number;
  page_start: number | null;
  section_title: string;
  content: string;
  is_focus: boolean;
}

export interface DocumentView {
  document: KbDocument;
  chunks: ViewChunk[];
  has_before: boolean;
  has_after: boolean;
}

export interface Conversation {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface SourceRef {
  marker: number;
  chunk_id: number;
  document_id: string;
  document_slug: string;
  document_title: string;
  category: string;
  confidentiality: Confidentiality;
  page_start: number | null;
  page_end: number | null;
  section_title: string;
  snippet: string;
  quote: string | null;
  quote_verified: boolean;
}

export interface TokenUsage {
  prompt: number;
  output: number;
  thoughts: number;
}

export interface ToolTrace {
  call_id: string;
  tool: string;
  args: Record<string, unknown>;
  ok: boolean;
  summary: string;
  latency_ms: number;
  error: string | null;
  hint: string | null;
  result_count: number;
  chunk_ids: number[];
}

export interface StepTrace {
  step: number;
  llm_latency_ms: number;
  usage: TokenUsage;
  rate_limit_wait_s: number;
  retries: number;
  tools: ToolTrace[];
}

export interface Message {
  id: string;
  author: "user" | "assistant";
  content: string;
  status: AnswerStatus | "error";
  created_at: string;
  citations: SourceRef[];
  abstained: boolean | null;
  follow_up_questions: string[];
  trace: StepTrace[];
  usage: TokenUsage | null;
  latency_ms: number | null;
  model: string | null;
}

export type AgentEvent =
  | { type: "run.started"; run_id: string; conversation_id: string; user_message_id: string }
  | { type: "step.started"; step: number }
  | {
      type: "tool.started";
      call_id: string;
      tool: string;
      label: string;
      args: Record<string, unknown>;
    }
  | {
      type: "tool.finished";
      call_id: string;
      tool: string;
      ok: boolean;
      summary: string;
      latency_ms: number;
      error: string | null;
    }
  | { type: "llm.retry"; attempt: number; wait_s: number; reason: string }
  | {
      type: "answer.final";
      message_id: string;
      answer: string;
      citations: SourceRef[];
      abstained: boolean;
      status: AnswerStatus;
      follow_up_questions: string[];
      usage: TokenUsage;
      latency_ms: number;
      model: string;
      trace: StepTrace[];
    }
  | { type: "run.error"; code: string; message: string; retryable: boolean }
  | { type: "heartbeat" }
  | { type: "done" };

export type AnswerFinalEvent = Extract<AgentEvent, { type: "answer.final" }>;
