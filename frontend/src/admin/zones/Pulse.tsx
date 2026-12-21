import { Bot, Sparkles } from 'lucide-react'

import { Badge } from '../../components/ui/Badge'
import { Card } from '../../components/ui/Card'
import { DataTable } from '../../components/ui/DataTable'
import { QueryBoundary } from '../../components/ui/QueryBoundary'
import { SkeletonGrid } from '../../components/ui/Skeleton'
import { useAiActions, useAiUsage } from '../api/queries'
import { PulseTraces } from './PulseTraces'

/**
 * Pulse: what the assistant costs, which of its changes people took back, and
 * the per-turn traces that explain both.
 */

const money = (value: number) => (value < 0.01 && value > 0 ? '<$0.01' : `$${value.toFixed(2)}`)

/**
 * Every figure says "estimated" and means it. The dollars are computed locally
 * from configurable rates so a spend cap can be enforced *before* a request -
 * which the provider's billing, lagging and organisation-wide, cannot do. When
 * the two disagree, the invoice is right and the rates want correcting.
 */
function Spend() {
  const query = useAiUsage(30)
  return (
    <Card title="Pulse spend" subtitle="Last 30 days, estimated from configured rates" icon={Bot} accent="discipline">
      <QueryBoundary query={query} loading={<SkeletonGrid count={2} />}>
        {(data) => (
          <>
            <dl className="grid grid-cols-2 gap-x-6 gap-y-4 sm:grid-cols-4">
              {[
                ['Estimated cost', money(data.totals.estimated_cost_usd)],
                ['Requests', data.totals.calls.toLocaleString()],
                ['Input tokens', data.totals.input_tokens.toLocaleString()],
                ['Output tokens', data.totals.output_tokens.toLocaleString()],
              ].map(([label, value]) => (
                <div key={label}>
                  <dt className="text-meta text-ink-subtle">{label}</dt>
                  <dd className="mt-1 tabular text-section text-ink">{value}</dd>
                </div>
              ))}
            </dl>

            {data.by_feature.length > 0 && (
              <div className="mt-4 flex flex-wrap gap-2">
                {data.by_feature.map((row) => (
                  <Badge key={row.feature} tone="neutral">
                    {row.feature}: {money(row.estimated_cost_usd)} over {row.calls}
                  </Badge>
                ))}
              </div>
            )}

            <div className="mt-4 flex flex-wrap items-center gap-2">
              <Badge tone="info">{data.chat_model}</Badge>
              <Badge tone="neutral">${data.monthly_budget_usd.toFixed(2)}/month cap per account</Badge>
              {data.totals.failures > 0 && <Badge tone="danger">{data.totals.failures} failed</Badge>}
              {!data.configured && <Badge tone="warning">No API key set</Badge>}
            </div>

            <p className="mt-3 text-meta text-ink-subtle">
              Estimated, not billed. These figures exist so a request can be refused before it is made;
              the provider invoice is the authority on what was charged.
            </p>
          </>
        )}
      </QueryBoundary>
    </Card>
  )
}

/**
 * Every change Pulse applies is logged with the rows it touched. One that is
 * undone, or edited afterwards, counts as revised. A type revised often is one
 * where Pulse guesses wrong - the list to improve from, highest first.
 */
function Actions() {
  const query = useAiActions(30)
  const label = (type: string) => type.replace(/_/g, ' ')
  return (
    <Card title="Pulse changes" subtitle={query.data ? `${query.data.total.toLocaleString()} applied in the last 30 days` : 'Last 30 days'}
          icon={Sparkles} accent="discipline">
      <QueryBoundary query={query} loading={<SkeletonGrid count={2} />}>
        {(data) => data.total === 0 ? (
          <p className="text-label text-ink-subtle">Pulse has not changed anything in the last 30 days.</p>
        ) : (
          <>
            <DataTable
              caption="Pulse changes by type"
              rowKey={(row) => row.type}
              rows={[...data.types].sort((a, b) => b.revision_rate - a.revision_rate)}
              columns={[
                { key: 'type', header: 'Change', render: (row) => <span className="capitalize">{label(row.type)}</span> },
                { key: 'applied', header: 'Applied', align: 'right', render: (row) => row.applied },
                { key: 'undone', header: 'Undone', align: 'right', render: (row) => row.undone },
                { key: 'corrected', header: 'Corrected', align: 'right', hideBelow: 'sm',
                  render: (row) => `${row.corrected}${row.corrected_by_hand ? ` (${row.corrected_by_hand} by hand)` : ''}` },
                { key: 'rate', header: 'Revised', align: 'right',
                  render: (row) => (
                    <span className={row.revision_rate >= 0.25 ? 'text-warning' : undefined}>
                      {Math.round(row.revision_rate * 100)}%
                    </span>
                  ) },
              ]}
            />
            <p className="mt-3 text-meta text-ink-subtle">
              Revised means undone, or changed afterwards on its page or by asking. Not every revision is a
              mistake, but the types at the top are the ones to look at first.
            </p>
          </>
        )}
      </QueryBoundary>
    </Card>
  )
}

export function Pulse() {
  return (
    <div className="flex flex-col gap-4">
      <Spend />
      <Actions />
      <PulseTraces />
    </div>
  )
}
