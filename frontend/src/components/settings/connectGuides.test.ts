import { describe, expect, it } from 'vitest'

import { GUIDES, sortConnections, when } from './connectGuides'

const base = { can_write: true, connected_at: '2026-12-01 10:00:00', last_used_at: null }

describe('sortConnections', () => {
  it('puts Claude and ChatGPT on their cards and anything else under other', () => {
    const sorted = sortConnections([
      { id: 1, app: 'Claude', ...base },
      { id: 2, app: 'My script', ...base },
      { id: 3, app: 'ChatGPT', ...base },
      { id: 4, app: 'Claude', ...base },
    ])
    expect(sorted.byApp.Claude.map((c) => c.id)).toEqual([1, 4])
    expect(sorted.byApp.ChatGPT.map((c) => c.id)).toEqual([3])
    expect(sorted.other.map((c) => c.id)).toEqual([2])
  })

  it('leaves both cards empty when nothing is connected', () => {
    const sorted = sortConnections([])
    expect(sorted.byApp).toEqual({ Claude: [], ChatGPT: [] })
    expect(sorted.other).toEqual([])
  })
})

describe('when', () => {
  const now = Date.parse('2026-12-20T12:00:00Z')
  it('reads the stamp as UTC', () => {
    expect(when('2026-12-20 11:59:50', now)).toBe('just now')
    expect(when('2026-12-20 11:45:00', now)).toBe('15 min ago')
    expect(when('2026-12-20 09:00:00', now)).toBe('3 h ago')
  })
  it('says not yet for a connection never used', () => {
    expect(when(null, now)).toBe('not yet')
  })
})

describe('GUIDES', () => {
  it('has a guide for each app, with the address step in it', () => {
    expect(GUIDES.map((g) => g.app)).toEqual(['Claude', 'ChatGPT'])
    for (const guide of GUIDES) {
      expect(guide.steps.length).toBeGreaterThanOrEqual(4)
      expect(guide.steps.filter((s) => s.address)).toHaveLength(1)
    }
  })
})
