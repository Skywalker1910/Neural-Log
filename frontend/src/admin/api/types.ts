/**
 * Response shapes for the admin API (admin/ on the server; the contract is
 * docs/admin/ADMIN-CENTER.md, "API").
 *
 * Times from the server are UTC. Most are "YYYY-MM-DD HH:MM:SS"; parseTime in
 * lib/format.ts also accepts ISO strings and epoch seconds, so a field that
 * changes representation does not break a screen.
 */

/* ------------------------------------------------------------------ auth */

export interface AdminIdentity {
  id: number
  username: string
  email: string | null
}

export interface SignedInSession {
  signed_in: true
  admin: AdminIdentity
  expires_at: string
  idle_expires_at: string
  stepped_up_until: string | null
  device: { label: string | null; fingerprint_tail: string | null }
}

export type AdminSession = SignedInSession | { signed_in: false }

/* -------------------------------------------------------------- overview */

export interface JobLease {
  name: string
  label: string
  holder: string | null
  expires_at: string | null
}

/** GET /api/admin/overview */
export interface AdminOverview {
  version: string
  commit: string
  registration_mode: 'open' | 'invite' | 'closed'
  database_integrity: string
  accounts: {
    total: number
    synthetic: number
    active: number
    active_this_week: number
    pending_deletion: number
  }
  attention: {
    pending_requests: number
    failed_email: number
    queued_email: number
    purging_within_7_days: number
    backup: BackupStatus
  }
  jobs: JobLease[]
}

/* ---------------------------------------------------------------- people */

export interface PendingDeletion {
  id: number
  username: string
  email: string | null
  created_at: string
  /** UTC, "YYYY-MM-DD HH:MM:SS". */
  deletion_requested_at: string
  /** UTC, "YYYY-MM-DD HH:MM:SS". */
  purge_after: string
}

export interface UserConnection {
  id: number
  client_name: string
  created_at: string
  last_used_at: string | null
}

/** GET /api/admin/users/<id> */
export interface UserDetail {
  user: AdminUser
  email: {
    address: string | null
    verified_at: string | null
    preferences: Record<string, boolean | string | number | null> | null
  }
  deletion: { scheduled_for: string } | null
  connections: UserConnection[]
  failed_sign_ins_24h: number
  counts: { activities: number; logged_days: number; workouts: number; meals: number }
}

/* --------------------------------------------------------------- content */

export type QuestionType = 'yes-no' | 'text' | 'rating' | 'time'

/** One core survey question: habits.habit_payload on the server. */
export interface CoreQuestion {
  /** The question's slug (habit_payload's id). */
  id: string | number
  /** The habits row id: what PUT and DELETE /survey/core/<id> address. */
  db_id?: number
  position?: number
  name: string
  type: QuestionType
  icon: string
  weight: number
  is_core?: boolean
  options?: string[]
}

export interface CoreQuestionInput {
  name: string
  type: QuestionType
  icon: string
  weight: number
  options: string[] | null
}

/* -------------------------------------------------------------- security */

export interface AuditEntry {
  id: number
  admin: string | null
  action: string
  target_type: string | null
  target_id: string | number | null
  detail: Record<string, unknown> | string | null
  outcome: string
  ip: string | null
  created_at: string
}

export interface SignInReport {
  app_failures: { username: string | null; ip: string | null; attempts: number; last_at: string }[]
  locked: { username?: string | null; ip?: string | null; retry_after: number }[]
  admin_failures: { username: string | null; ip: string | null; reason: string; created_at: string }[]
}

export interface AccountConnection {
  id: number
  username: string
  user_id: number
  client_name: string
  created_at: string
  last_used_at: string | null
}

export interface AdminSessionRow {
  id: number
  admin: string
  device_label: string | null
  fingerprint_tail: string | null
  ip: string | null
  user_agent: string | null
  created_at: string
  last_seen_at: string | null
  expires_at: string
  current: boolean
}

/* --------------------------------------------------------------- devices */

/** What the device's certificate says; null when Caddy did not pass it. */
export interface DeviceCertificate {
  subject: string
  organisation: string | null
  issuer: string
  serial: string
  not_before: string
  not_after: string
  days_left: number
  key: string
  signature: string | null
  client_auth: boolean
}

export interface EnrolledDevice {
  admin: string
  you: boolean
  label: string | null
  fingerprint: string | null
  enrolled_at: string | null
  last_login_at: string | null
  disabled: boolean
  active_sessions: number
}

export interface SeenDevice {
  fingerprint: string
  fingerprint_tail: string | null
  enrolled_for: string | null
  label: string | null
  current: boolean
  first_seen: string | null
  last_seen: string | null
  sessions: number
  last_ip: string | null
  last_user_agent: string | null
}

export interface DevicesReport {
  device_check: boolean
  this_device: {
    fingerprint: string | null
    label: string | null
    enrolled: boolean
    certificate: DeviceCertificate | null
  }
  enrolled: EnrolledDevice[]
  seen: SeenDevice[]
  refused: { last_30_days: number; recent: { username: string | null; ip: string | null; at: string | null }[] }
}

/* ---------------------------------------------------------------- system */

export interface SystemReport {
  version: string
  commit: string
  python: string
  sqlite: string
  database: { size_bytes: number; wal_bytes: number; integrity: string }
  migrations: { applied: number; latest: string | null; pending: string[] }
  backup: BackupStatus
  config: { name: string; set: boolean }[]
  tables: { name: string; rows: number }[]
}

/* ------------------------------------------- carried over from the old page */

export interface InviteCode {
  id: number
  code: string
  label: string | null
  created_by: string
  used_by: string | null
  created_at: string
  used_at: string | null
  revoked: number
}

export interface AdminUser {
  id: number
  username: string
  email: string | null
  is_active: boolean
  leaderboard_opt_out: boolean
  is_synthetic: boolean
  created_at: string
  activity_count: number
  logged_days: number
  last_logged_on: string | null
  total_xp: number
  /** The account has a confirmed email address. */
  email_confirmed?: boolean
  /** Deleted by its owner, waiting out the 30 days. */
  pending_deletion?: boolean
}

/** GET /api/admin/stats: what is stored across the app. */
export interface AdminStats {
  accounts: {
    total: number
    synthetic: number
    active: number
    active_this_week: number
  }
  logging: {
    activities: number
    days: number
  }
  features: {
    workouts: number
    meals: number
    learning_sessions: number
    goals: number
    habits: number
  }
  registration_mode: 'open' | 'invite' | 'closed'
  database_integrity: string
  /** The release this instance is running, from the VERSION file. */
  version: string
  /** The commit the image was built from. 'unknown' outside CI. */
  commit: string
  backup: BackupStatus
}

/**
 * What the nightly backup script said about itself.
 *
 * Every field is a claim made by something the app does not run, so `known`
 * gates the rest: a fresh instance has no status file, and that is not the same
 * as a failure. Reporting "FAILED" at somebody on their first afternoon teaches
 * them to ignore the indicator, which costs more than saying nothing would.
 */
export interface BackupStatus {
  known: boolean
  /** Why nothing is known, when `known` is false. */
  reason?: string
  ok?: boolean
  /**
   * Whether the snapshot left the instance.
   *
   * Separate from `ok` on purpose. A backup written successfully to the same
   * disk as the database defends against deleting the wrong thing, and not at
   * all against losing the instance.
   */
  offsite?: boolean
  finished_at?: string | null
  age_hours?: number | null
  /** Older than a missed run's worth of grace. */
  stale?: boolean
  message?: string
  users?: number | null
  logged_days?: number | null
  local_copies?: number | null
}

/**
 * What the assistant has cost, for the Pulse zone.
 *
 * `estimated` is always true and the UI must say so. These dollars are computed
 * from configurable rates so a spend cap can be enforced before a request is
 * made - something the provider's own billing, which lags and reports the whole
 * organisation, cannot do. The invoice remains the authority.
 */
/** Per action type, how often the assistant's changes were taken back. */
export interface AiActionsReport {
  days: number
  total: number
  types: {
    type: string
    applied: number
    undone: number
    corrected: number
    corrected_by_hand: number
    people: number
    revision_rate: number
  }[]
}

export interface AiUsageReport {
  days: number
  estimated: boolean
  configured: boolean
  chat_model: string
  extraction_model: string
  monthly_budget_usd: number
  totals: {
    calls: number
    failures: number
    input_tokens: number
    output_tokens: number
    cached_input_tokens: number
    estimated_cost_usd: number
  }
  by_feature: { feature: string; calls: number; estimated_cost_usd: number }[]
  by_day: { day: string; calls: number; estimated_cost_usd: number }[]
}

/** One Pulse turn, as the Pulse zone lists it. Holds no content. */
export interface PulseTrace {
  id: number
  created_at: string
  username: string | null
  feature: string
  tier: string | null
  models: string[]
  route_reason: string | null
  prefetched: string | null
  tools: { name: string; ms: number; ok: boolean; writes: boolean }[]
  calls: number
  input_tokens: number
  output_tokens: number
  cached_input_tokens: number
  estimated_cost_usd: number
  latency_ms: number
  first_text_ms: number | null
  outcome: string
  feedback: 1 | -1 | null
}

export interface PulseTracesReport {
  days: number
  estimated: boolean
  summary: {
    turns: number
    median_latency_ms: number
    median_first_text_ms: number
    cost_per_turn_usd: number
    calls_per_turn: number
    cache_hit_pct: number
    thumbs_up: number
    thumbs_down: number
    by_model: { model: string; calls: number; cost: number }[]
    by_tier: { tier: string; turns: number }[]
    by_reason: { reason: string; turns: number }[]
  }
  page: number
  pages: number
  per_page: number
  total: number
  traces: PulseTrace[]
}
