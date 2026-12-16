import { useEffect } from 'react'
import { useLocation } from 'react-router'

/**
 * Points at the rows the assistant just changed, after it navigates here.
 *
 * The assistant links to a page with `?highlight=food_entries:41,food_entries:42`.
 * Each page marks its rows with `data-entity="table:id"`, and this flashes the
 * ones named and scrolls the first into view. It waits briefly for them,
 * because the page's data is usually still loading when the route changes.
 *
 * One hook in the shell rather than one per page, so a page only has to put
 * the attribute on its rows to take part.
 */
export function useEntityHighlight() {
  const location = useLocation()

  useEffect(() => {
    const raw = new URLSearchParams(location.search).get('highlight')
    if (!raw) return
    const keys = raw.split(',').filter((key) => /^[a-z_]+:\d+$/.test(key))
    if (!keys.length) return

    let tries = 0
    let flashed = false
    const timer = window.setInterval(() => {
      tries += 1
      const found = keys
        .map((key) => document.querySelector<HTMLElement>(`[data-entity="${key}"]`))
        .filter((element): element is HTMLElement => element !== null)
      if (found.length || tries > 30) {
        window.clearInterval(timer)
        if (!found.length || flashed) return
        flashed = true
        found[0].scrollIntoView({ block: 'center', behavior: 'smooth' })
        for (const element of found) {
          element.classList.remove('entity-flash')
          // Restart the animation if the same row is pointed at twice.
          void element.offsetWidth
          element.classList.add('entity-flash')
          window.setTimeout(() => element.classList.remove('entity-flash'), 2600)
        }
      }
    }, 150)
    return () => window.clearInterval(timer)
  }, [location.pathname, location.search])
}
