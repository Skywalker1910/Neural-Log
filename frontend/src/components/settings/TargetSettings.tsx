import { useState } from 'react'
import { Dumbbell, SlidersHorizontal } from 'lucide-react'

import { useProfile, useSaveProfile } from '../../api/queries'
import { Badge } from '../ui/Badge'
import { Button } from '../ui/Button'
import { Card } from '../ui/Card'
import { Field, TextInput } from '../ui/Field'
import { QueryBoundary } from '../ui/QueryBoundary'
import { SkeletonCard } from '../ui/Skeleton'
import { cn } from '../../lib/cn'
import { asUnit, type WeightUnit } from '../../lib/units'
import { useZoneDraft } from './zoneDrafts'

/**
 * Targets you can set by hand.
 *
 * Every one of these is optional, and leaving it blank is the better default:
 * `resolve_targets` derives an estimate from your baselines and reports
 * `sources: estimated`, which the UI can be honest about. A number typed here
 * becomes `set` and is never overruled by an estimate - so the badge beside each
 * field is load-bearing, not decoration.
 */
const TARGETS: { key: string; label: string; unit: string; hint: string; source: string }[] = [
  { key: 'calorie_target', label: 'Calories', unit: 'kcal', source: 'calories',
    hint: 'Blank uses your daily energy estimate, adjusted for your goal.' },
  { key: 'protein_target_g', label: 'Protein', unit: 'g', source: 'protein',
    hint: 'Blank uses grams per kg of body weight, higher on a cut.' },
  { key: 'carb_target_g', label: 'Carbohydrate', unit: 'g', source: 'carbs',
    hint: 'Blank uses whatever the calorie budget has left.' },
  { key: 'fat_target_g', label: 'Fat', unit: 'g', source: 'fat',
    hint: 'Blank uses a quarter of your calories.' },
  { key: 'water_target_ml', label: 'Water', unit: 'ml', source: 'water',
    hint: 'Does not depend on body composition, so this one has a fixed default.' },
  { key: 'step_target', label: 'Steps', unit: '', source: 'steps',
    hint: 'Feeds Stamina over a trailing window.' },
  { key: 'sleep_target_minutes', label: 'Sleep', unit: 'min', source: 'sleep',
    hint: 'Feeds Recovery. Duration only — the schedule lives on your profile.' },
  { key: 'weekly_study_minutes', label: 'Weekly study', unit: 'min', source: 'study',
    hint: 'Feeds Knowledge.' },
]

export function TargetSettings() {
  const query = useProfile()
  const save = useSaveProfile()
  const [draft, setDraft] = useState<Record<string, string>>({})
  const dirty = Object.keys(draft).length > 0

  const commit = async () => {
    const payload: Record<string, number | null> = {}
    for (const [key, value] of Object.entries(draft)) {
      payload[key] = value === '' ? null : Number(value)
    }
    await save.mutateAsync(payload)
    setDraft({})
  }
  // Inside a Settings zone, "Save and close" saves these; on its own, the card
  // keeps a Save button.
  const inZone = useZoneDraft('targets', dirty, commit)

  return (
    <QueryBoundary query={query} loading={<SkeletonCard />}>
      {(data) => {
        return (
          <Card
            title="Targets"
            subtitle="What the scoring engine measures your days against"
            icon={SlidersHorizontal}
            accent="discipline"
            action={inZone ? undefined : (
              <Button variant="primary" size="sm" disabled={!dirty} loading={save.isPending}
                      onClick={() => { void commit().catch(() => undefined) }}>
                Save
              </Button>
            )}
          >
            <div className="grid gap-4 sm:grid-cols-2">
              {TARGETS.map((target) => {
                const stored = (data.profile as Record<string, unknown> | null)?.[target.key]
                const value = draft[target.key] ?? (stored == null ? '' : String(stored))
                const source = data.targets.sources?.[target.source]

                return (
                  <Field
                    key={target.key}
                    label={target.label}
                    hint={
                      <span className="flex flex-wrap items-center gap-1.5">
                        {source === 'set' ? (
                          <Badge tone="success">Set by you</Badge>
                        ) : source === 'estimated' ? (
                          <Badge tone="neutral">Estimated</Badge>
                        ) : null}
                        <span>{target.hint}</span>
                      </span>
                    }
                  >
                    {(id) => (
                      <TextInput
                        id={id}
                        type="number"
                        inputMode="numeric"
                        placeholder={target.unit ? `— ${target.unit}` : '—'}
                        value={value}
                        onChange={(event) =>
                          setDraft((current) => ({ ...current, [target.key]: event.target.value }))
                        }
                      />
                    )}
                  </Field>
                )
              })}
            </div>

            <p className="mt-4 text-meta text-ink-subtle">
              Changing a target re-judges your history, not just today — a new calorie target
              changes what every past day was aiming at.
            </p>

            {save.isError && (
              <p className="mt-3 text-label text-danger">
                Could not save those targets. Your edits are still here — try again.
              </p>
            )}
          </Card>
        )
      }}
    </QueryBoundary>
  )
}

/**
 * Which unit a weight you type means.
 *
 * A preference, not a conversion. `exercise_sets.weight_unit` stores what each
 * set was lifted in, so changing this decides what the *next* number means and
 * leaves every recorded session reading exactly as it did.
 */
export function UnitSettings() {
  const query = useProfile()
  const save = useSaveProfile()
  const saved = asUnit(query.data?.profile.weight_unit)
  const [choice, setChoice] = useState<WeightUnit | null>(null)
  const unit = choice ?? saved
  const dirty = choice !== null && choice !== saved
  const inZone = useZoneDraft('units', dirty, async () => {
    if (choice) await save.mutateAsync({ weight_unit: choice })
    setChoice(null)
  })

  return (
    <Card
      title="Units"
      subtitle="What a weight means when you type it"
      icon={Dumbbell}
      accent="fitness"
    >
      <div className="flex flex-wrap items-center gap-3">
        <span className="flex overflow-hidden rounded-pill border border-line">
          {(['kg', 'lb'] as const).map((option: WeightUnit) => (
            <button
              key={option}
              type="button"
              disabled={query.isPending || save.isPending}
              onClick={() => (inZone ? setChoice(option) : save.mutate({ weight_unit: option }))}
              aria-pressed={unit === option}
              className={cn(
                'px-4 py-1.5 text-label transition-colors disabled:opacity-60',
                unit === option
                  ? 'bg-fitness/20 text-fitness'
                  : 'text-ink-muted hover:text-ink',
              )}
            >
              {option === 'kg' ? 'Kilograms' : 'Pounds'}
            </button>
          ))}
        </span>
        <span className="text-meta text-ink-subtle">
          Where new sets start. Each exercise can still be switched while you log it,
          and nothing already recorded changes.
        </span>
      </div>

      {save.isError && (
        <p className="mt-3 text-label text-danger">Could not save that. Try again.</p>
      )}
    </Card>
  )
}
