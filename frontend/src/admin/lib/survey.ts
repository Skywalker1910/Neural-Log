import type { CoreQuestion, CoreQuestionInput, QuestionType } from '../api/types'

/**
 * Validation for a core survey question, mirroring survey_api._clean on the
 * server so the editor can say what is wrong before a round trip. The server
 * still checks everything.
 */

export const QUESTION_TYPES: { value: QuestionType; label: string; hint: string }[] = [
  { value: 'yes-no', label: 'Yes or no', hint: 'Scored: yes earns its weight' },
  { value: 'time', label: 'Choice of times', hint: 'Pick one of two or more options' },
  { value: 'text', label: 'Short answer', hint: 'Free text' },
  { value: 'rating', label: 'Rating', hint: 'Never scored, so its weight is 0' },
]

/** app.py's ICON_KEYS: the icons the server keeps. Anything else becomes 'default'. */
export const ICON_KEYS = ['default', 'sun', 'coffee', 'workout', 'code', 'chess', 'breakfast', 'lunch', 'water', 'sleep'] as const

export interface QuestionDraft {
  name: string
  type: QuestionType
  icon: string
  weight: string
  /** One option per line. */
  options: string
}

export const emptyDraft = (): QuestionDraft => ({ name: '', type: 'yes-no', icon: 'default', weight: '1', options: '' })

export const draftFrom = (question: CoreQuestion): QuestionDraft => ({
  name: question.name,
  type: question.type,
  icon: question.icon || 'default',
  weight: String(question.weight ?? 0),
  options: (question.options ?? []).join('\n'),
})

export function validateDraft(draft: QuestionDraft): { input: CoreQuestionInput | null; errors: Partial<Record<keyof QuestionDraft, string>> } {
  const errors: Partial<Record<keyof QuestionDraft, string>> = {}
  const name = draft.name.trim()
  if (!name) errors.name = 'A question needs some text.'
  else if (name.length > 200) errors.name = 'Keep it to 200 characters.'

  const weight = Number(draft.weight)
  if (draft.type !== 'rating' && (!/^\d+$/.test(draft.weight.trim()) || weight < 0 || weight > 5)) {
    errors.weight = 'A whole number from 0 to 5.'
  }

  const options = draft.options.split('\n').map((line) => line.trim()).filter(Boolean)
  if (draft.type === 'time' && options.length < 2) errors.options = 'A choice of times needs at least two options.'

  if (Object.keys(errors).length) return { input: null, errors }
  return {
    input: {
      name,
      type: draft.type,
      icon: draft.icon || 'default',
      weight: draft.type === 'rating' ? 0 : weight,
      options: draft.type === 'time' ? options : null,
    },
    errors,
  }
}
