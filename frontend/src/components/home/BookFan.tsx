import { useLayoutEffect, useRef, useState, type CSSProperties } from 'react'

import { BookPreview, type BookKind } from '../ui/BookPreview'
import './bookFan.css'

/** How much of each covered book shows, as a share of a cover's width. */
const PEEK = 0.42
/** Space between the revealed cover and the next book along. */
const GAP = 14
const MAX_COVER = 232
/** Breathing room either side of the row, inside the card. */
const MARGIN = 12
const BOOK_KINDS: BookKind[] = ['exercise', 'recipe', 'journal', 'newspaper']

/*
  The collection as books leaning on one another along a shelf. Each one covers
  the right of the book before it, so you see a slice of every cover. Pointing at
  one slides the books after it to the right until its whole cover shows, and the
  row recentres so nothing leaves the card. A click opens the same reader the
  Library does.

  Positions are computed rather than left to flex, because each book moves by a
  different amount depending on which one is revealed, and CSS cannot express
  "everything after the hovered sibling".
*/
export function BookFan() {
  const frame = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(0)
  // The first book starts revealed, so the fan never opens on a row of slices.
  const [active, setActive] = useState(0)
  // The book a touch landed on while still covered: that tap reveals, it does not open.
  const revealOnly = useRef<number | null>(null)

  useLayoutEffect(() => {
    const element = frame.current
    if (!element) return
    const observer = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width))
    observer.observe(element)
    return () => observer.disconnect()
  }, [])

  const count = BOOK_KINDS.length
  // Widest cover whose revealed layout still fits: one full cover, one cover's
  // worth of slide-out, and a peek of every other book.
  const cover = Math.max(0, Math.min(MAX_COVER, (width - GAP - MARGIN * 2) / (2 + (count - 2) * PEEK)))
  const step = cover * PEEK
  const span = cover * 2 + (count - 2) * step + GAP
  const start = Math.max(0, (width - span) / 2)

  return (
    <div ref={frame} className="book-fan" style={{ height: cover ? cover * (4 / 3) + 34 : undefined }}
>
      {cover > 0 && BOOK_KINDS.map((kind, index) => {
        const after = index > active
        const x = start + index * step + (after ? cover - step + GAP : 0)
        return <BookPreview
          key={kind}
          kind={kind}
          caption={false}
          className={index === active ? 'book-fan-item is-revealed' : 'book-fan-item'}
          style={{ width: cover, transform: `translateX(${x}px)`, zIndex: index === active ? count + 1 : index + 1 } as CSSProperties}
          revealHandlers={{
            onPointerDown: (event) => { revealOnly.current = event.pointerType !== 'mouse' && index !== active ? index : null },
            onPointerEnter: (event) => { if (event.pointerType === 'mouse') setActive(index) },
            // Keyboard focus reveals; the focus a tap gives is handled by the click.
            onFocus: (event) => { if (event.currentTarget.matches(':focus-visible')) setActive(index) },
          }}
          // On a touch screen there is no hover, so the first tap reveals the
          // cover and the second one opens it.
          beforeOpen={() => {
            if (revealOnly.current === index) {
              revealOnly.current = null
              setActive(index)
              return false
            }
            return true
          }}
        />
      })}
    </div>
  )
}
