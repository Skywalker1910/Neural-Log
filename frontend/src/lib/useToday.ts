import { useEffect, useState } from 'react'

import { todayISO } from './date'

/**
 * The user's local date, kept current.
 *
 * A dashboard left open overnight used to keep showing yesterday as "today"
 * until it was reloaded. This re-renders at the next local midnight, and again
 * whenever the tab becomes visible, because a laptop asleep at midnight never
 * fires the timer and wakes up a day behind.
 */
export function useToday(): string {
  const [today, setToday] = useState(todayISO)

  useEffect(() => {
    const refresh = () => setToday(todayISO())
    const now = new Date()
    const midnight = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1)
    // A second past midnight, so the new date is unambiguously in effect.
    const timer = window.setTimeout(refresh, midnight.getTime() - now.getTime() + 1000)
    document.addEventListener('visibilitychange', refresh)
    return () => {
      window.clearTimeout(timer)
      document.removeEventListener('visibilitychange', refresh)
    }
  }, [today])

  return today
}
