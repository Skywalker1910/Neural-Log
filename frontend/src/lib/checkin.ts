import type { ChecklistItem } from '../api/types'

/** How much of an item's weight a given answer earns. Mirrors item_credit() in
 *  scoring/engine.py so the progress ring matches what the server will score. */
export function creditFor(item: ChecklistItem, answer: string | undefined): number {
  if (!answer) return 0
  if (item.type === 'rating') return 0
  if (item.type === 'yes-no') return answer.toLowerCase().startsWith('yes') ? 1 : 0
  if (item.type === 'time') {
    const index = (item.options ?? []).indexOf(answer)
    const ladder = [1, 0.8, 0.55, 0.3]
    if (index < 0) return 0.5
    return ladder[index] ?? ladder[ladder.length - 1]
  }
  return 1
}

/** Weighted completion and answered count, rating items excluded from both. */
export function completionOf(items: ChecklistItem[], answers: Record<string, string>) {
  let total = 0
  let earned = 0
  let answered = 0
  for (const item of items) {
    if (item.type === 'rating') continue
    total += item.weight
    earned += item.weight * creditFor(item, answers[item.name])
    if (answers[item.name]) answered += 1
  }
  return { completion: total ? Math.round((earned / total) * 100) : 0, answered }
}
