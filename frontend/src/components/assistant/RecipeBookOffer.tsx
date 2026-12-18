import { useState } from 'react'
import { Link } from 'react-router'
import { useQueryClient } from '@tanstack/react-query'
import { ArrowUpRight, BookPlus, Check } from 'lucide-react'

import { api } from '../../api/client'
import type { AppliedAction } from '../../api/assistant'
import { Button } from '../ui/Button'

/**
 * "Add Shrimp rice bowl to your recipe book?" - asked once a dish from a photo
 * is logged.
 *
 * The dish is saved either way, because the logged meal points at it, but it
 * stays out of the recipe book and the food list until the person says so: one
 * lunch is not a recipe. Yes puts it in the book; Not now leaves it out.
 */
export function RecipeBookOffer({ offer }: { offer: NonNullable<AppliedAction['offer']> }) {
  const queryClient = useQueryClient()
  const [state, setState] = useState<'asking' | 'saving' | 'kept' | 'declined'>('asking')
  const [error, setError] = useState<string | null>(null)

  async function keep() {
    setState('saving')
    setError(null)
    try {
      await api.post(`/api/dishes/${offer.recipe_id}/keep`, {})
      setState('kept')
      await queryClient.invalidateQueries()
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Could not add it.')
      setState('asking')
    }
  }

  if (state === 'declined') return null

  if (state === 'kept') {
    return (
      <p className="mt-3 flex flex-wrap items-center gap-1.5 text-meta text-ink-muted" role="status">
        <Check size={14} className="text-success" aria-hidden />
        {offer.name} is in your recipe book.
        <Link to="/nutrition/book" className="inline-flex items-center gap-0.5 text-caption font-medium text-brand-hover hover:underline">
          Recipe book <ArrowUpRight size={12} aria-hidden />
        </Link>
      </p>
    )
  }

  return (
    <div className="mt-3 border-t border-success/25 pt-3" role="group" aria-label="Recipe book">
      <p className="text-meta text-ink">Add {offer.name} to your recipe book, to log it again in one tap?</p>
      {error && <p className="mt-1 text-meta text-danger">{error}</p>}
      <div className="mt-2 flex flex-wrap gap-2">
        <Button size="sm" variant="secondary" icon={BookPlus} loading={state === 'saving'} onClick={() => void keep()}>
          Add to recipe book
        </Button>
        <Button size="sm" variant="ghost" disabled={state === 'saving'} onClick={() => setState('declined')}>
          Not now
        </Button>
      </div>
    </div>
  )
}
