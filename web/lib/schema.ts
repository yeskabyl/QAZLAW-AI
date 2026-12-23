// Written by backend/scripts/api_types.py from the API itself. Do not change it by hand.

export type AccountView = {
  email: string
  csrf_token: string
  session_ends: string
}

export type ActStatus = "in_force" | "repealed" | "terminated" | "unknown"

export type AgentId = "orchestrator" | "legal_researcher" | "retrieval" | "legal_analyst" | "contract_reviewer" | "compliance" | "risk_analyst" | "fact_checker" | "legal_writer"

export type AgentMessage = {
  message_id: string
  task_id: string
  sender: AgentId
  recipient: AgentId
  sent_at: string
  in_reply_to?: string | null
  body: Assignment | RetrievalQuery | ReworkRequest | RunResult
}

export type ApprovalKind = "send_document" | "change_contract" | "external_action" | "confirm_interpretation"

export type ApprovalView = {
  approval_id: string
  task_id: string
  summary: string
  recipient: string | null
  text: string
  expires_at: string
  decided: boolean
}

export type AskedView = {
  approval_id: string
  asked_at: string
  decided_at: string | null
  approved: boolean | null
}

export type Assignment = {
  kind?: "assignment"
  step_id: string
  objective: string
}

export type BlockView = {
  text: string
  retold: boolean
  status: StatementStatus | null
  label: string | null
  sources: number[]
  claim_ids: string[]
  finding_ids: string[]
}

export type ClaimKind = "legal_rule" | "interpretation" | "assumption" | "missing_information"

export type ClauseView = {
  clause_id: string
  name: string
  heading: string | null
  text: string
  page: number | null
  reviewed: boolean
  summary: string | null
  obligations: Obligation[]
  finding_ids: string[]
  sources: number[]
}

export type Confidence = "high" | "medium" | "low"

export type Credentials = {
  email: string
  password: string
}

export type Currency = "in_force" | "not_in_force" | "unconfirmed"

export type Decision = {
  approved: boolean
}

export type ErrorCode = "not_signed_in" | "wrong_credentials" | "wrong_token" | "foreign_page" | "not_found" | "method_not_allowed" | "still_open" | "already_decided" | "conflict" | "length_required" | "too_large" | "invalid_request" | "file_refused" | "too_many_requests" | "too_many_open" | "daily_limit" | "http_error" | "internal" | "unavailable"

export type ErrorView = {
  error: Problem
}

export type Failure = "timeout" | "rate_limited" | "unavailable" | "invalid_output" | "invalid_input" | "refused" | "permission_denied" | "budget_exhausted" | "cancelled"

export type FileKind = "pdf" | "docx"

export type FindingKind = "ambiguous" | "possibly_unfair" | "conflict_with_law" | "missing_provision"

export type FindingView = {
  finding_id: string
  kind: FindingKind
  kind_label: string
  status: StatementStatus
  label: string
  title: string
  explanation: string
  clauses: string[]
  clause_ids: string[]
  claim_ids: string[]
  risk: RiskView | null
}

export type FoundArticle = {
  evidence_id: string
  act: string
  article: string
  title: string
  language: Language
  url: string
}

export type Language = "kaz" | "rus" | "eng"

export type NewestEdition = {
  act_id: string
  title: string
  act_type: string
  act_number: string | null
  adoption_date: string | null
  edition_date: string
  source_url: string
  status: ActStatus
  status_checked_at: string
}

export type Obligation = {
  party: string
  duty: string
  deadline?: string | null
}

export type OpenApproval = {
  approval_id: string
  kind: ApprovalKind
  summary: string
  recipient: string | null
  expires_at: string
}

export type Outcome = "completed" | "capped" | "failed"

export type OwnedTask = {
  task_id: string
  request: TaskRequest
  status: TaskStatus
  version: number
  created_at: string
}

export type PlatformStatus = {
  worker: Pulse | "absent" | "unknown"
  model_provider: string
  laws_checked_at: string | null
  max_upload_mb: number
  document_days: number
}

export type Problem = {
  code: ErrorCode
  message: string
  reason?: Rejection | null
}

export type Pulse = "with_model" | "without_model"

export type Question = {
  text: string
  reply_language: Language
  as_of?: string | null
}

export type QuoteView = {
  source: number
  text: string
}

export type Readiness = {
  status: "ready" | "not_ready"
  database: boolean
  redis: boolean
}

export type Rejection = "wrong_type" | "old_or_locked_word" | "password" | "macros" | "too_large" | "too_long" | "broken" | "no_text" | "garbled" | "too_many" | "deleted"

export type ReportView = {
  report_id: string
  task_id: string
  question: string
  language: Language
  as_of: string
  created_at: string
  ai_generated: boolean
  sections: SectionView[]
  statements: StatementView[]
  findings: FindingView[]
  clauses: ClauseView[]
  sources: SourceView[]
  limitations: string[]
  counts: Partial<Record<StatementStatus, number>>
}

export type RetrievalQuery = {
  kind?: "retrieval_query"
  text: string
  as_of: string
  languages: Language[]
  act_id?: string | null
  article?: string | null
  limit?: number
}

export type Review = {
  reply_language: Language
  as_of?: string | null
}

export type ReworkRequest = {
  kind?: "rework_request"
  reasons: Partial<Record<string, string>>
  cycle: number
}

export type RiskLevel = "critical" | "high" | "medium" | "low" | "informational"

export type RiskView = {
  level: RiskLevel
  label: string
  confidence: Confidence
  confidence_label: string
  confidence_reason: string
  consequence: string
  lawyer_question: string | null
}

export type RunResult = {
  kind?: "run_result"
  outcome: Outcome
  failure?: Failure | null
  usage: Usage
  event_seqs?: number[]
}

export type SectionKind = "notice" | "answer" | "remarks" | "applicable_law" | "analysis" | "risks" | "sources" | "limitations" | "lawyer_review"

export type SectionView = {
  kind: SectionKind
  title: string
  blocks: BlockView[]
}

export type SourceView = {
  number: number
  evidence_id: string
  act: string
  article: string
  title: string
  headings: string[]
  language: Language
  text: string
  url: string
  edition_date: string
  currency: Currency
  currency_note: string
  changed: boolean
}

export type Started = {
  task_id: string
}

export type StatementStatus = "verified_fact" | "interpretation" | "assumption" | "missing_information" | "unconfirmed" | "rejected"

export type StatementView = {
  claim_id: string
  kind: ClaimKind
  status: StatementStatus
  label: string
  text: string
  doubts: string[]
  checker_note: string | null
  quotes: QuoteView[]
  builds_on: string[]
}

export type StepView = {
  step_id: string
  agent: AgentId
  cycle: number
  started_at?: string | null
  ended_at?: string | null
  outcome?: Outcome | null
  why?: string | null
}

export type StoredDocument = {
  document_id: string
  name: string
  kind: FileKind
  size: number
  created_at: string
  delete_after: string
}

export type TaskRequest = {
  text: string
  reply_language: Language
  as_of: string
  document_ids?: string[]
}

export type TaskStatus = "queued" | "running" | "awaiting_approval" | "completed" | "partial" | "failed" | "cancelled"

export type TaskView = {
  task_id: string
  version: number
  status: TaskStatus
  question: string
  reply_language: Language
  as_of: string
  document_id: string | null
  created_at: string
  ended_at: string | null
  active: AgentId[]
  steps: StepView[]
  sources: FoundArticle[]
  statements: Partial<Record<StatementStatus, number>>
  questions: AskedView[]
  approval: OpenApproval | null
  report_id: string | null
}

export type Trace = {
  spans: TraceSpan[]
  messages: AgentMessage[]
  used: Usage
}

export type TraceSpan = {
  span_id: string
  parent_id?: string | null
  task_id: string
  agent: AgentId | null
  kind: "agent_run" | "model_call" | "tool_call" | "approval_wait"
  name: string
  started_at: string
  ended_at?: string | null
  attempt?: number
  failure?: Failure | null
  usage?: Usage
  input_ref?: string | null
  output_ref?: string | null
}

export type Usage = {
  turns?: number
  tool_calls?: number
  input_tokens?: number
  cached_input_tokens?: number
  output_tokens?: number
  seconds?: number
}

