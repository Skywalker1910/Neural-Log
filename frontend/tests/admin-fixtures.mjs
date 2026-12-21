/**
 * Shared fixtures for the admin center's browser tests (admin-center.mjs,
 * email-console.mjs, admin-account-requests.mjs). Not a test itself.
 *
 * The admin SPA is served from dist-admin by
 * `npx vite preview --config vite.admin.config.ts --port 4174`, and the admin
 * API is faked per test with page.route. These shapes follow the contract in
 * docs/admin/ADMIN-CENTER.md, "API".
 */

export const adminURL = process.env.ADMIN_TEST_URL || 'http://127.0.0.1:4174'

const inMinutes = minutes => new Date(Date.now() + minutes * 60_000).toISOString()

export const signedInSession = (username = 'boss') => ({
  signed_in: true,
  admin: { id: 1, username, email: `${username}@example.com` },
  expires_at: inMinutes(8 * 60),
  idle_expires_at: inMinutes(15),
  stepped_up_until: null,
  device: { label: 'Studio desktop', fingerprint_tail: '9f3a' },
})

export const OVERVIEW = {
  version: '2.7.0', commit: 'abcdef1234567', registration_mode: 'invite', database_integrity: 'ok',
  accounts: { total: 6, synthetic: 2, active: 5, active_this_week: 3, pending_deletion: 1 },
  attention: {
    pending_requests: 2, failed_email: 1, queued_email: 4, purging_within_7_days: 1,
    backup: { known: true, ok: true, offsite: false, age_hours: 5, stale: false, local_copies: 3 },
  },
  jobs: [
    { name: 'weekly_letters', label: 'Weekly letters', holder: 'web-1:42', expires_at: inMinutes(3) },
    { name: 'account_purge', label: 'Account purge', holder: null, expires_at: '2026-12-21 03:00:00' },
  ],
}

export const STATS = {
  accounts: { total: 6, synthetic: 2, active: 5, active_this_week: 3 },
  logging: { activities: 120, days: 48 },
  features: { workouts: 12, meals: 40, learning_sessions: 9, goals: 4, habits: 7 },
  registration_mode: 'invite', database_integrity: 'ok', version: '2.7.0', commit: 'abcdef1234567',
  backup: { known: false, reason: 'no status file' },
}

/** A body for the read-only endpoints every zone may touch, or undefined. */
export function commonBody(path, username = 'boss') {
  switch (path) {
    case '/api/admin/auth/session': return signedInSession(username)
    case '/api/admin/overview': return OVERVIEW
    case '/api/admin/stats': return STATS
    case '/api/admin/users': return []
    case '/api/admin/account-deletions': return []
    case '/api/admin/invite-codes': return []
    case '/api/admin/registration': return { mode: 'invite' }
    case '/api/admin/ai-usage': return {
      days: 30, estimated: true, configured: true, chat_model: 'gpt-5-mini', extraction_model: 'gpt-5-nano', monthly_budget_usd: 5,
      totals: { calls: 0, failures: 0, input_tokens: 0, output_tokens: 0, cached_input_tokens: 0, estimated_cost_usd: 0 },
      by_feature: [], by_day: [],
    }
    case '/api/admin/survey/core': return { questions: [] }
    case '/api/admin/security/sign-ins': return { app_failures: [], locked: [], admin_failures: [] }
    case '/api/admin/security/sessions': return { sessions: [] }
    case '/api/admin/system': return {
      version: '2.7.0', commit: 'abcdef1', python: '3.13.1', sqlite: '3.47.0',
      database: { size_bytes: 5_242_880, wal_bytes: 65_536, integrity: 'ok' },
      migrations: { applied: 43, latest: '043_drop_is_admin', pending: [] },
      backup: { known: false, reason: 'no status file' }, config: [], tables: [],
    }
    default: return undefined
  }
}

/** Chrome logs every non-2xx fetch; the refusals these tests provoke on purpose are not errors. */
export const expectedFetchError = text =>
  /Failed to load resource: the server responded with a status of (400|401|403|409|428|429)/.test(text)
