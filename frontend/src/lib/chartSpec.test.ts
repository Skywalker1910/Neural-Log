import { describe, expect, it } from 'vitest'

import type { ChartSpec } from '../api/assistant'
import { chartAccent, chartData, chartLabel, hasData, unitSuffix } from './chartSpec'

function spec(overrides: Partial<ChartSpec> = {}): ChartSpec {
  return {
    id: 'chart-1',
    type: 'line',
    title: 'Sleep by day',
    metric: 'sleep_hours',
    unit: 'h',
    accent: 'recovery',
    bucket: 'day',
    range: { from: '2026-12-15', to: '2026-12-17', days: 3 },
    observed_days: 2,
    missing_days: 1,
    summary: 'Sleep averaged 7.5 h across 2 of 3 days logged (Dec 15 to Dec 17 2026).',
    series: [{
      key: 'sleep_hours', label: 'Sleep',
      points: [
        { x: '2026-12-15', label: 'Dec 15', value: 7 },
        { x: '2026-12-16', label: 'Dec 16', value: null },
        { x: '2026-12-17', label: 'Dec 17', value: 8 },
      ],
    }],
    ...overrides,
  }
}

describe('Pulse chart specs', () => {
  it('keeps a missing day as a gap, never a zero', () => {
    expect(chartData(spec()).map((point) => point.value)).toEqual([7, null, 8])
  })

  it('reads the range, the logged days and the gaps aloud', () => {
    const label = chartLabel(spec())
    expect(label).toContain('Sleep by day.')
    expect(label).toContain('2 of 3 days logged')
    expect(label).toContain('1 of 3 days have nothing logged.')
  })

  it('uses the design-system accent the server named, or the brand colour', () => {
    expect(chartAccent(spec())).toBe('recovery')
    expect(chartAccent(spec({ accent: 'chartreuse' }))).toBe('brand')
  })

  it('formats units the way the server writes them', () => {
    expect(unitSuffix('kcal')).toBe(' kcal')
    expect(unitSuffix('/5')).toBe('/5')
    expect(unitSuffix('')).toBe('')
  })

  it('knows when there is nothing to draw', () => {
    const empty = spec({ series: [{ key: 'x', label: 'X', points: [{ x: 'a', label: 'a', value: null }] }] })
    expect(hasData(empty)).toBe(false)
    expect(hasData(spec())).toBe(true)
    expect(chartData(spec({ series: [] }))).toEqual([])
  })
})
