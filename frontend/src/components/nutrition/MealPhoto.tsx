import { useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Camera, Check, ImagePlus, Loader2, Search, Undo2, UtensilsCrossed } from 'lucide-react'

import { api } from '../../api/client'
import {
  readMealPhoto, type AppliedAction, type MealPhotoResult, type PlateItem, type ProposedAction,
} from '../../api/assistant'
import type { Food, Meal } from '../../api/types'
import { ProposalCard } from '../assistant/ProposalCard'
import { Badge } from '../ui/Badge'
import { Button } from '../ui/Button'
import { Modal } from '../ui/Modal'
import { cn } from '../../lib/cn'
import { prepareImage } from '../../lib/imageCapture'
import { FoodPicker } from './FoodPicker'

const MEALS: Meal[] = ['breakfast', 'lunch', 'dinner', 'snack']

interface MealPhotoProps {
  open: boolean
  onClose: () => void
  date: string
  meal: Meal
}

type Stage = 'capture' | 'reading' | 'review' | 'saved'

/**
 * "Photo of my plate": one picture in, a meal to check out.
 *
 * The server names what it sees and guesses grams; everything after that is
 * the person's. The card opens with every portion already editable, items that
 * matched nothing are listed underneath with a few foods to tap, and nothing
 * is logged until Save - after which Undo takes it back.
 */
export function MealPhoto({ open, onClose, date, meal: initialMeal }: MealPhotoProps) {
  const queryClient = useQueryClient()
  const cameraRef = useRef<HTMLInputElement>(null)
  const uploadRef = useRef<HTMLInputElement>(null)

  const [stage, setStage] = useState<Stage>('capture')
  const [meal, setMeal] = useState<Meal>(initialMeal)
  const [preview, setPreview] = useState<string | null>(null)
  const [result, setResult] = useState<MealPhotoResult | null>(null)
  const [actions, setActions] = useState<ProposedAction[]>([])
  const [version, setVersion] = useState(0)
  const [unmatched, setUnmatched] = useState<PlateItem[]>([])
  const [picking, setPicking] = useState<PlateItem | null>(null)
  const [saving, setSaving] = useState(false)
  const [applied, setApplied] = useState<AppliedAction[]>([])
  const [error, setError] = useState<string | null>(null)

  function reset() {
    if (preview) URL.revokeObjectURL(preview)
    setPreview(null)
    setResult(null)
    setActions([])
    setUnmatched([])
    setApplied([])
    setError(null)
    setStage('capture')
  }

  function close() {
    // An unanswered photo proposal is discarded rather than left pending, so
    // it does not turn up later in the Pulse panel as a Save nobody asked for.
    if (stage === 'review' && result) {
      void api.post(`/api/assistant/proposals/${result.proposal.id}/discard`, {}).catch(() => {})
    }
    reset()
    onClose()
  }

  async function handleImage(image: File | undefined) {
    if (!image) return
    setError(null)
    setStage('reading')
    try {
      const prepared = await prepareImage(image)
      setPreview(prepared.previewUrl)
      const read = await readMealPhoto(prepared.blob, { meal, date })
      setResult(read)
      setActions(read.proposal.actions)
      setUnmatched(read.unmatched)
      setVersion((value) => value + 1)
      setStage('review')
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'That photo did not work.')
      setStage('capture')
    }
  }

  function addFood(item: PlateItem, food: { food_id: number; name: string }) {
    setActions((current) => current.map((action, index) => (index === 0
      ? { ...action, items: [...(action.items ?? []), { food_id: food.food_id, name: food.name, grams: item.estimated_grams }] }
      : action)))
    setUnmatched((current) => current.filter((entry) => entry !== item))
    // Re-seed the card from the updated list; its own edits are already in it.
    setVersion((value) => value + 1)
    setPicking(null)
  }

  async function save(draft: ProposedAction[]) {
    if (!result) return
    setSaving(true)
    setError(null)
    try {
      const response = await api.post<{ success: boolean; failed: string | null; actions: AppliedAction[] }>(
        `/api/assistant/proposals/${result.proposal.id}/apply`, { actions: draft },
      )
      if (response.failed) setError(`Partly saved. ${response.failed}`)
      setApplied(response.actions)
      setStage('saved')
      await queryClient.invalidateQueries()
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Could not save that.')
    } finally {
      setSaving(false)
    }
  }

  async function undo(action: AppliedAction) {
    setError(null)
    try {
      const response = await api.post<{ success: boolean; action: AppliedAction }>(
        `/api/assistant/actions/${action.id}/undo`, {},
      )
      setApplied((current) => current.map((item) => (item.id === action.id ? response.action : item)))
      await queryClient.invalidateQueries()
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Could not undo that.')
    }
  }

  return (
    <>
      <Modal
        open={open && !picking}
        onClose={close}
        title="Photo of my plate"
        description="Take a photo of what you are eating. Portions are estimates for you to check; nothing is logged until you save."
      >
        <input ref={cameraRef} type="file" accept="image/*" capture="environment" className="sr-only"
               onChange={(event) => void handleImage(event.target.files?.[0])} />
        <input ref={uploadRef} type="file" accept="image/jpeg,image/png,image/webp" className="sr-only"
               onChange={(event) => void handleImage(event.target.files?.[0])} />

        {(stage === 'capture' || stage === 'reading') && (
          <div className="flex flex-col items-center gap-4 py-2 text-center">
            <div className="flex flex-wrap justify-center gap-1.5" role="group" aria-label="Which meal">
              {MEALS.map((option) => (
                <button
                  key={option}
                  type="button"
                  aria-pressed={meal === option}
                  onClick={() => setMeal(option)}
                  className={cn(
                    'rounded-full border px-3 py-1 text-meta capitalize transition-colors',
                    meal === option
                      ? 'border-lifestyle bg-lifestyle/15 text-lifestyle'
                      : 'border-line text-ink-muted hover:border-line-strong hover:text-ink',
                  )}
                >
                  {option}
                </button>
              ))}
            </div>
            <div className="flex size-16 items-center justify-center rounded-full bg-surface-raised">
              {stage === 'reading'
                ? <Loader2 size={26} className="animate-spin text-nutrition" aria-hidden />
                : <UtensilsCrossed size={26} className="text-nutrition" aria-hidden />}
            </div>
            <p className="max-w-sm text-meta text-ink-subtle" role="status">
              {stage === 'reading'
                ? 'Looking at your plate…'
                : 'Fit the whole plate in the frame, from a little above. The photo is read once and never kept.'}
            </p>
            <div className="flex flex-wrap justify-center gap-2">
              <Button variant="primary" icon={Camera} loading={stage === 'reading'} onClick={() => cameraRef.current?.click()}>
                Take a photo
              </Button>
              <Button variant="secondary" icon={ImagePlus} disabled={stage === 'reading'} onClick={() => uploadRef.current?.click()}>
                Choose a photo
              </Button>
            </div>
          </div>
        )}

        {stage === 'review' && result && (
          <div className="flex min-w-0 flex-col gap-4">
            <div className="flex min-w-0 items-start gap-3">
              {preview && (
                <img src={preview} alt="Your plate" className="size-20 shrink-0 rounded-md border border-line object-cover" />
              )}
              <ul className="min-w-0 flex-1 text-meta text-ink-subtle" aria-label="What the photo shows">
                {result.items.map((item, index) => (
                  <li key={index} className="truncate">
                    {item.name} · about {item.estimated_grams} g
                    {item.food ? ` → ${item.food.name}` : ' → not matched'}
                    {item.confidence === 'low' && ' (unsure)'}
                  </li>
                ))}
              </ul>
            </div>

            <ProposalCard
              key={`${result.proposal.id}:${version}`}
              actions={actions}
              saving={saving}
              error={error}
              startEditing
              onChange={setActions}
              onSave={(draft) => void save(draft)}
              onDiscard={close}
            />

            {unmatched.length > 0 && (
              <section aria-label="Not matched" className="flex flex-col gap-2">
                <p className="text-label text-ink">Pick what these were</p>
                {unmatched.map((item, index) => (
                  <div key={`${item.name}-${index}`} className="flex min-w-0 flex-col gap-2 rounded-md border border-line bg-surface-base p-3">
                    <p className="text-label text-ink">
                      {item.name} <span className="text-meta text-ink-subtle">· about {item.estimated_grams} g</span>
                    </p>
                    <div className="flex flex-wrap gap-1.5">
                      {item.suggestions.map((suggestion) => (
                        <button
                          key={suggestion.food_id}
                          type="button"
                          onClick={() => addFood(item, suggestion)}
                          className="inline-flex max-w-full items-center gap-1.5 rounded-full border border-line px-3 py-1 text-meta text-ink-muted transition-colors hover:border-line-strong hover:text-ink"
                        >
                          <span className="truncate">{suggestion.name}</span>
                          {suggestion.origin !== 'library' && <Badge tone="success" className="shrink-0 capitalize">{suggestion.origin}</Badge>}
                        </button>
                      ))}
                      <Button size="sm" variant="ghost" icon={Search} onClick={() => setPicking(item)}>
                        Search
                      </Button>
                    </div>
                  </div>
                ))}
              </section>
            )}
          </div>
        )}

        {stage === 'saved' && (
          <div className="flex flex-col gap-3">
            <p className="flex items-center gap-2 text-label text-ink"><Check size={16} className="text-success" aria-hidden /> Logged</p>
            <ul className="flex flex-col gap-2">
              {applied.map((action) => (
                <li key={action.id} className="flex min-w-0 items-center gap-2 rounded-md border border-line bg-surface-base px-3 py-2">
                  <span className={cn('min-w-0 flex-1 text-meta', action.status === 'undone' ? 'text-ink-subtle line-through' : 'text-ink-muted')}>
                    {action.summary}
                  </span>
                  {action.undoable && (
                    <Button size="sm" variant="ghost" icon={Undo2} onClick={() => void undo(action)}>Undo</Button>
                  )}
                </li>
              ))}
            </ul>
            {error && <p className="text-label text-danger">{error}</p>}
            <div className="flex justify-end">
              <Button variant="primary" onClick={() => { reset(); onClose() }}>Done</Button>
            </div>
          </div>
        )}

        {stage !== 'review' && stage !== 'saved' && error && (
          <p className="mt-2 text-label text-danger" role="alert">{error}</p>
        )}
      </Modal>

      {picking && (
        <FoodPicker
          open
          title={`What was "${picking.name}"?`}
          onClose={() => setPicking(null)}
          onSelect={(food: Food) => addFood(picking, { food_id: food.id, name: food.name })}
        />
      )}
    </>
  )
}
