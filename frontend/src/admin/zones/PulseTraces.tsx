import { useState } from 'react'
import { ChevronLeft, ChevronRight, ThumbsDown, ThumbsUp, Timer } from 'lucide-react'

import { usePulseTraces } from '../api/queries'
import type { PulseTrace } from '../api/types'
import { Badge } from '../../components/ui/Badge'
import { Button } from '../../components/ui/Button'
import { Card } from '../../components/ui/Card'
import { DataTable } from '../../components/ui/DataTable'

/**
 * One row per Pulse turn: what it ran on, why, what it did and what it cost.
 *
 * The spend card says how much; this says why. A slow turn shows which tool or
 * which request took the time, a luna turn that escalated says so in its route,
 * and the aggregates answer the questions that decide what to tune next -
 * median latency, cost per turn, how much of the prefix the cache served, and
 * how the turns split between models.
 *
 * Traces hold no content - tool names, timings and counts only - so listing
 * them here shows nobody's food or messages.
 */

const money = (value: number) => (value > 0 && value < 0.001 ? '<$0.001' : `$${value.toFixed(value < 0.1 ? 4 : 2)}`)
const seconds = (ms: number) => `${(ms / 1000).toFixed(ms < 10_000 ? 1 : 0)} s`
const when = (value: string) =>
  new Date(`${value.replace(' ', 'T')}Z`).toLocaleString(undefined, {
    month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit',
  })

function TierBadge({ tier }: { tier: string | null }) {
  const tone = tier === 'luna' ? 'success' : tier === 'sol' ? 'warning' : 'info'
  return <Badge tone={tone}>{tier ?? 'none'}</Badge>
}

function Tools({ trace }: { trace: PulseTrace }) {
  if (!trace.tools.length) {
    return <span className="text-ink-subtle">{trace.prefetched ? `${trace.prefetched} attached` : 'none'}</span>
  }
  return (
    <span className="text-meta">
      {trace.tools.map((tool, index) => (
        <span key={index} className={tool.ok ? undefined : 'text-danger'} title={`${tool.ms} ms`}>
          {index > 0 && ' → '}
          {tool.name}
        </span>
      ))}
    </span>
  )
}

export function PulseTraces() {
  const [page, setPage] = useState(1)
  const query = usePulseTraces(30, page)
  const data = query.data
  if (!data) return null
  if (data.total === 0) {
    return (
      <Card title="Pulse traces" subtitle="Last 30 days" icon={Timer} accent="brand">
        <p className="text-label text-ink-subtle">No Pulse turns in the last 30 days.</p>
      </Card>
    )
  }

  const { summary } = data
  return (
    <Card
      title="Pulse traces"
      subtitle={`${summary.turns.toLocaleString()} turns in the last 30 days, estimated`}
      icon={Timer}
      accent="brand"
    >
      <dl className="grid grid-cols-2 gap-x-6 gap-y-4 sm:grid-cols-4">
        {[
          ['Median latency', seconds(summary.median_latency_ms)],
          ['Cost per turn', money(summary.cost_per_turn_usd)],
          ['Cache hit', `${summary.cache_hit_pct}%`],
          ['Requests per turn', summary.calls_per_turn.toString()],
        ].map(([label, value]) => (
          <div key={label}>
            <dt className="text-meta text-ink-subtle">{label}</dt>
            <dd className="mt-1 tabular text-section text-ink">{value}</dd>
          </div>
        ))}
      </dl>

      <div className="mt-4 flex flex-wrap items-center gap-2">
        {summary.by_model.map((row) => (
          <Badge key={row.model} tone="neutral">
            {row.model}: {row.calls} requests, {money(row.cost)}
          </Badge>
        ))}
        {summary.by_tier.map((row) => (
          <Badge key={row.tier} tone="neutral">{row.tier}: {row.turns} turns</Badge>
        ))}
        {(summary.thumbs_up > 0 || summary.thumbs_down > 0) && (
          <Badge tone="neutral">
            <ThumbsUp size={12} aria-hidden className="mr-1 inline" />{summary.thumbs_up}
            <ThumbsDown size={12} aria-hidden className="ml-2 mr-1 inline" />{summary.thumbs_down}
          </Badge>
        )}
      </div>

      <div className="mt-4">
        <DataTable
          caption="Pulse turns, newest first"
          rowKey={(row) => row.id}
          rows={data.traces}
          columns={[
            { key: 'when', header: 'When', render: (row) => <span className="tabular text-meta">{when(row.created_at)}</span> },
            { key: 'who', header: 'Who', hideBelow: 'md', render: (row) => row.username ?? 'deleted' },
            { key: 'tier', header: 'Model', render: (row) => <TierBadge tier={row.tier} /> },
            { key: 'route', header: 'Route', hideBelow: 'sm',
              render: (row) => <code className="text-caption text-ink-muted">{row.route_reason}</code> },
            { key: 'tools', header: 'Tools', hideBelow: 'md', render: (row) => <Tools trace={row} /> },
            { key: 'latency', header: 'Time', align: 'right', render: (row) => <span className="tabular">{seconds(row.latency_ms)}</span> },
            { key: 'cost', header: 'Cost', align: 'right', hideBelow: 'sm',
              render: (row) => <span className="tabular">{money(row.estimated_cost_usd)}</span> },
            { key: 'outcome', header: 'Outcome', align: 'right', hideBelow: 'sm',
              render: (row) => (
                <span className={row.outcome.startsWith('error') ? 'text-danger' : undefined}>
                  {row.outcome}
                  {row.feedback === 1 && <ThumbsUp size={12} aria-label="rated good" className="ml-1.5 inline text-success" />}
                  {row.feedback === -1 && <ThumbsDown size={12} aria-label="rated bad" className="ml-1.5 inline text-danger" />}
                </span>
              ) },
          ]}
        />
      </div>

      {data.pages > 1 && (
        <div className="mt-3 flex items-center justify-end gap-2">
          <Button size="sm" variant="ghost" icon={ChevronLeft} disabled={page <= 1} onClick={() => setPage(page - 1)}>
            Newer
          </Button>
          <span className="tabular text-meta text-ink-subtle">Page {data.page} of {data.pages}</span>
          <Button size="sm" variant="ghost" icon={ChevronRight} iconPosition="end" disabled={page >= data.pages}
                  onClick={() => setPage(page + 1)}>
            Older
          </Button>
        </div>
      )}

      <p className="mt-3 text-meta text-ink-subtle">
        Costs are estimated from configured rates. Traces hold tool names, timings and token counts,
        never what anyone said.
      </p>
    </Card>
  )
}
