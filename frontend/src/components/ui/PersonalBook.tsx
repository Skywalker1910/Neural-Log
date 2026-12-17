import { BookOpen, ChevronLeft, ChevronRight, List, Pointer } from 'lucide-react'
import { useEffect, useRef, useState, type CSSProperties, type PointerEvent, type ReactNode } from 'react'

import { usePrefersReducedMotion } from '../../lib/usePrefersReducedMotion'
import { BookBackCover, BookCover } from './BookCover'
import './personalBook.css'

export interface BookPage {
  id: string
  title: string
  chapter: string
  content: ReactNode
  /** Render the content edge to edge, without the book's chapter header. */
  bare?: boolean
  /** Leave the page out of the contents (it is still turned through). */
  listed?: boolean
}

export type BookKind = 'recipe' | 'exercise' | 'journal' | 'newspaper'

const HINT_KEY = 'neurallog.book.swipe-hint'

function hintSeen() {
  try { return window.localStorage.getItem(HINT_KEY) === 'seen' } catch { return true }
}

function rememberHint() {
  try { window.localStorage.setItem(HINT_KEY, 'seen') } catch { /* private mode: it shows again next time */ }
}

interface Turn {
  target: number
  direction: number
  progress: number
  released: boolean
  commit: boolean
}

interface Gesture {
  pointer: number
  x: number
  y: number
  started: number
  width: number
  /** The swipe runs off the back cover, so it wraps to the front instead of turning. */
  wraps: boolean
}

export function PersonalBook({ title, subtitle, pages, kind = 'journal', activeId, onPageChange, cover, back, labels, emptyIndex }: {
  title: string
  subtitle: string
  pages: BookPage[]
  kind?: BookKind
  activeId?: string
  onPageChange?: (id: string) => void
  /** Replaces the cloth cover, e.g. a newspaper's front page. */
  cover?: ReactNode
  /** Replaces the cloth back cover, e.g. a newspaper's back page. */
  back?: ReactNode
  labels?: { cover?: string; index?: string; hint?: string; contents?: string; back?: string; endpaper?: string }
  emptyIndex?: string
}) {
  const [selected, setSelected] = useState('cover')
  const [wide, setWide] = useState(false)
  const [turn, setTurnState] = useState<Turn | null>(null)
  // The pointer handlers read the turn from this ref, not from the render they
  // were created in. A quick flick can deliver pointerup before React has
  // re-rendered with the turn pointermove just started; reading stale state
  // there left the page held mid-turn with nothing to release it.
  const turnRef = useRef<Turn | null>(null)
  const stage = useRef<HTMLDivElement>(null)
  const spreadRef = useRef<HTMLDivElement>(null)
  const gesture = useRef<Gesture | null>(null)
  const reduced = usePrefersReducedMotion()
  // A one-time swipe lesson for single-page (phone) books. It plays over the
  // page without blocking it, and the first touch or turn puts it away.
  const [hint, setHint] = useState(false)
  // A short fade when the book wraps from its back cover to its front.
  const [arriving, setArriving] = useState(false)

  function setTurn(next: Turn | null) {
    turnRef.current = next
    setTurnState(next)
  }

  const listed = pages.filter((entry) => entry.listed !== false)
  const indexCount = Math.max(1, Math.ceil(listed.length / 10))
  const contentsTitle = labels?.contents ?? 'Contents'
  const indexPages: BookPage[] = Array.from({ length: indexCount }, (_, index) => ({
    id: `contents-${index}`, title: index ? `${contentsTitle}, continued` : contentsTitle, chapter: 'Find your page',
    content: <nav aria-label={`${contentsTitle} ${index + 1}`} className="book-index">
      {listed.slice(index * 10, index * 10 + 10).map((entry, offset, group) => <div key={entry.id}>
        {(offset === 0 || group[offset - 1].chapter !== entry.chapter) && <h3>{entry.chapter}</h3>}
        <button type="button" onClick={() => navigate(entry.id)}>
          <span>{entry.title}</span><i /><span>{1 + indexCount + pages.indexOf(entry)}</span>
        </button>
      </div>)}
      {listed.length === 0 && <p>{emptyIndex ?? 'Your first entry will begin this volume.'}</p>}
    </nav>,
  }))
  const body: BookPage[] = [
    { id: 'cover', title, chapter: subtitle, content: cover ?? <BookCover kind={kind === 'newspaper' ? 'journal' : kind} title={title} subtitle={subtitle} /> },
    ...indexPages, ...pages,
  ]
  const contentLast = body.length - 1
  // Open as a spread, the back cover is a left-hand leaf (odd), so the book can
  // close onto it the way it closes onto its front. An endpaper fills the gap
  // when the pages end on a left-hand leaf.
  const leaves: BookPage[] = [
    ...body,
    ...(wide && body.length % 2 === 0 ? [{ id: 'endpaper', title: '', chapter: '', content: null }] : []),
    { id: 'back-cover', title, chapter: '', content: back ?? <BookBackCover kind={kind === 'newspaper' ? 'journal' : kind} title={title} /> },
  ]
  const backIndex = leaves.length - 1
  const requestedId = activeId ?? selected
  const found = leaves.findIndex((entry) => entry.id === requestedId)
  const page = Math.max(0, found)
  const spread = wide && page > 0 ? page - (page % 2 === 0 ? 1 : 0) : page
  const last = backIndex

  useEffect(() => {
    if (!stage.current) return
    const observer = new ResizeObserver(([entry]) => {
      const isWide = entry.contentRect.width >= 720
      setWide(isWide)
      if (!isWide && entry.contentRect.width > 0 && !hintSeen()) setHint(true)
    })
    observer.observe(stage.current)
    return () => observer.disconnect()
  }, [])

  useEffect(() => {
    if (!hint) return
    const timeout = window.setTimeout(() => { rememberHint(); setHint(false) }, 5200)
    return () => window.clearTimeout(timeout)
  }, [hint])

  useEffect(() => {
    if (!arriving) return
    const timeout = window.setTimeout(() => setArriving(false), 420)
    return () => window.clearTimeout(timeout)
  }, [arriving])

  const targetId = turn ? leaves[turn.target]?.id : undefined
  const turningCover = Boolean(turn && [spread, turn.target].some((index) => index === 0 || (wide && index === backIndex)))
  useEffect(() => {
    if (!turn?.released || !targetId) return
    const timeout = window.setTimeout(() => {
      if (turn.commit) {
        setSelected(targetId)
        onPageChange?.(targetId)
      }
      turnRef.current = null
      setTurnState(null)
    }, reduced ? 0 : turningCover ? 650 : 430)
    return () => window.clearTimeout(timeout)
  }, [turn, targetId, onPageChange, reduced, turningCover])

  // A safety net: a page that stops moving mid-turn (the browser kept the end
  // of the gesture from us) falls back flat rather than staying held up.
  useEffect(() => {
    if (!turn || turn.released) return
    const timeout = window.setTimeout(() => {
      const current = turnRef.current
      if (current && !current.released) {
        gesture.current = null
        turnRef.current = { ...current, progress: 0, released: true, commit: false }
        setTurnState(turnRef.current)
      }
    }, 1500)
    return () => window.clearTimeout(timeout)
  }, [turn])

  function navigate(id: string) {
    if (turnRef.current) return
    if (hint) dismissHint()
    setSelected(id)
    onPageChange?.(id)
  }

  function dismissHint() {
    rememberHint()
    setHint(false)
  }

  /** Past the back cover is the front cover again: the book reads in a loop. */
  function wrapsAt(direction: number) {
    return direction > 0 && spread >= last
  }

  function wrapToCover() {
    navigate('cover')
    if (!reduced) setArriving(true)
  }

  function targetFor(direction: number) {
    if (direction > 0) return spread === 0 ? 1 : Math.min(last, spread + (wide ? 2 : 1))
    return Math.max(0, spread - (wide ? 2 : 1))
  }

  function flip(direction: number) {
    if (turnRef.current) return
    if (hint) dismissHint()
    if (wrapsAt(direction)) return wrapToCover()
    const target = targetFor(direction)
    if (target === spread) return
    setTurn({ target, direction, progress: 0, released: false, commit: false })
    window.requestAnimationFrame(() => window.requestAnimationFrame(() => {
      setTurn({ target, direction, progress: 1, released: true, commit: true })
    }))
  }

  function pointerDown(event: PointerEvent<HTMLDivElement>) {
    if (hint) dismissHint()
    const target = event.target as HTMLElement
    // Controls keep their own gestures. A text field does too once you are
    // typing in it; on a touchscreen, a swipe across one you are not editing
    // still turns the page, as a journal page is mostly its writing box.
    const field = target.closest('input,textarea')
    const editing = field && (event.pointerType !== 'touch' || field === document.activeElement)
    if (turnRef.current || !event.isPrimary || event.button !== 0 ||
        target.closest('button,a,select,[data-no-turn]') || editing) return
    const pointer = event.pointerId
    gesture.current = { pointer, x: event.clientX, y: event.clientY, started: event.timeStamp, width: event.currentTarget.clientWidth / (wide ? 2 : 1), wraps: false }
    // Hear the finger lift wherever it lands, not only over the spread: a
    // capture lost to a re-render or a text field must not strand the turn.
    const end = (lifted: globalThis.PointerEvent) => {
      if (lifted.pointerId !== pointer) return
      window.removeEventListener('pointerup', end, true)
      window.removeEventListener('pointercancel', end, true)
      finish(pointer, lifted.clientX, lifted.timeStamp, lifted.type === 'pointercancel')
    }
    window.addEventListener('pointerup', end, true)
    window.addEventListener('pointercancel', end, true)
  }

  function pointerMove(event: PointerEvent<HTMLDivElement>) {
    const start = gesture.current
    const current = turnRef.current
    if (!start || start.pointer !== event.pointerId || current?.released) return
    const distance = event.clientX - start.x
    if (!current && !start.wraps && Math.abs(event.clientY - start.y) > Math.abs(distance)) {
      gesture.current = null
      return
    }
    if (Math.abs(distance) < 8 && !current) return
    const direction = current?.direction ?? (distance < 0 ? 1 : -1)
    if (!current && wrapsAt(direction)) {
      start.wraps = true
      return
    }
    const target = targetFor(direction)
    if (target === spread) return
    event.currentTarget.setPointerCapture(event.pointerId)
    const progress = Math.min(0.99, Math.max(0, -distance * direction / start.width))
    setTurn({ target, direction, progress, released: false, commit: false })
  }

  function pointerUp(event: PointerEvent<HTMLDivElement>, cancelled = false) {
    finish(event.pointerId, event.clientX, event.timeStamp, cancelled)
  }

  function finish(pointer: number, x: number, at: number, cancelled: boolean) {
    const start = gesture.current
    if (!start || start.pointer !== pointer) return
    gesture.current = null
    if (spreadRef.current?.hasPointerCapture(pointer)) spreadRef.current.releasePointerCapture(pointer)
    const current = turnRef.current
    const travelled = x - start.x
    if (!current) {
      if (start.wraps && !cancelled && travelled < -35) wrapToCover()
      return
    }
    if (current.released) return
    const quick = at - start.started < 350 && Math.abs(travelled) > 35
    const commit = !cancelled && (current.progress > 0.22 || quick)
    setTurn({ ...current, progress: commit ? 1 : 0, released: true, commit })
  }

  /** A leaf index that exists, or null for the empty slot beside a closed cover. */
  function at(index: number | null) {
    return index !== null && index < leaves.length ? index : null
  }

  function leaf(index: number | null, side: string, hidden = false) {
    const entry = index === null ? undefined : leaves[index]
    const special = entry && (entry.id === 'cover' || entry.id === 'back-cover' || entry.id === 'endpaper')
    return <div className={`book-paper ${side} ${!entry ? 'book-absent' : ''} ${entry?.id === 'cover' ? 'book-cover-paper' : ''} ${entry?.id === 'back-cover' ? 'book-back-paper' : ''}`} inert={hidden || !entry} aria-hidden={hidden || !entry || undefined}>
      {entry?.id === 'endpaper' && <div className="book-endpaper"><BookOpen size={32} /><p>{labels?.endpaper ?? 'Room for what comes next.'}</p><span>Your collection keeps growing.</span></div>}
      {entry && special && entry.id !== 'endpaper' && entry.content}
      {entry && !special && (entry.bare ? <>
        <div className="book-paper-content">{entry.content}</div>
        <footer><span>{title}</span><span>{index}</span></footer>
      </> : <>
        <header><span>{entry.chapter}</span><h2>{entry.title}</h2></header>
        <div className="book-paper-content">{entry.content}</div>
        <footer><span>{title}</span><span>{index}</span></footer>
      </>)}
    </div>
  }

  const left = spread === 0 ? null : spread
  const right = spread === 0 ? 0 : at(spread + 1)
  const target = turn?.target ?? spread
  const forward = (turn?.direction ?? 1) > 0
  const targetLeft = target === 0 ? null : target
  const targetRight = target === 0 ? 0 : at(target + 1)
  const progress = turn?.progress ?? 0
  // Closed on either cover, a wide book sits centred: shifted right of the
  // spine on its front, left of it on its back.
  const coverOffset = wide ? (spread === 0 ? 1 - progress : target === 0 ? progress : 0) : 0
  const backOffset = wide ? (spread === backIndex ? 1 - progress : target === backIndex ? progress : 0) : 0
  const lift = Math.sin(progress * Math.PI)
  const label = page === 0
    ? labels?.cover ?? 'Cover'
    : spread === backIndex
      ? labels?.back ?? 'Back cover'
      : `Page ${spread}${wide && spread + 1 <= contentLast ? `–${spread + 1}` : ''} of ${contentLast}`

  return <section className={`personal-book book-${kind}`} aria-label={title}>
    <div className="book-toolbar">
      <button type="button" disabled={Boolean(turn)} onClick={() => navigate('cover')}><BookOpen size={15} /> {labels?.cover ?? 'Cover'}</button>
      <button type="button" disabled={Boolean(turn)} onClick={() => navigate('contents-0')}><List size={15} /> {labels?.index ?? 'Index'}</button>
      <span>{labels?.hint ?? 'Drag a page · swipe to turn'}</span>
    </div>
    <div ref={stage} className="book-stage">
      <div ref={spreadRef} className={`book-spread ${wide ? 'book-wide' : 'book-single'} ${spread === 0 && !turn ? 'book-closed' : ''} ${spread === backIndex && wide && !turn ? 'book-closed-back' : ''} ${turningCover ? 'book-cover-turn' : ''} ${turn?.released ? 'book-positioning' : ''} ${arriving ? 'book-arriving' : ''}`}
        style={{ '--binding-inset': `${50 * coverOffset}%`, '--binding-inset-end': `${50 * backOffset}%`, transform: `translateX(${25 * (backOffset - coverOffset)}%) translateY(${reduced ? 0 : -lift * (turningCover ? 14 : 2)}px)` } as CSSProperties}
        tabIndex={0} role="group" aria-label="Book pages" onPointerDown={pointerDown} onPointerMove={pointerMove}
        onPointerUp={pointerUp} onPointerCancel={(event) => pointerUp(event, true)}
        onLostPointerCapture={(event) => {
          // Re-rendering a page's content mid-turn can drop the capture while
          // the finger is still down. Take it back; only a pointer that has
          // really gone (taking it back throws) ends the turn, as cancelled.
          if (gesture.current?.pointer !== event.pointerId) return
          try { event.currentTarget.setPointerCapture(event.pointerId) } catch { pointerUp(event, true) }
        }}
        onKeyDown={(event) => {
          if ((event.target as HTMLElement).closest('input,textarea,select,button,a')) return
          if (event.key === 'ArrowRight' || event.key === 'ArrowLeft') {
            event.preventDefault()
            flip(event.key === 'ArrowRight' ? 1 : -1)
          }
        }}>
        <div className="book-binding" aria-hidden />
        {wide ? <>
          {leaf(turn && !forward ? targetLeft : left, 'book-left', Boolean(turn))}
          {leaf(turn && forward ? targetRight : right, 'book-right', Boolean(turn))}
        </> : leaf(turn ? target : spread, 'book-right', Boolean(turn))}
        {turn && <div className={`book-turning ${forward ? 'book-forward' : 'book-backward'} ${turn.released ? 'book-settling' : ''}`}
          aria-hidden inert style={{ '--turn': `${progress * (forward ? -180 : 180)}deg`, '--shade': lift * 0.65, '--page-lift': `${lift * (turningCover ? 26 : 12)}px`, '--page-bend': `${turningCover ? 0 : lift * (forward ? -1 : 1)}deg` } as CSSProperties}>
          <div className="book-face book-front">{leaf(wide ? (forward ? right : left) : spread, '', true)}</div>
          <div className="book-face book-back">{leaf(wide ? (forward ? targetLeft : targetRight) : target, '', true)}</div>
        </div>}
      </div>
      {hint && <div className="book-swipe-hint" role="status">
        <div className="book-swipe-track" aria-hidden><ChevronLeft size={16} /><Pointer size={30} className="book-swipe-hand" /><ChevronRight size={16} /></div>
        <p><strong>Swipe left</strong> for the next page<br /><strong>Swipe right</strong> to go back</p>
      </div>}
    </div>
    <div className="book-controls">
      <button type="button" aria-label="Previous pages" disabled={spread === 0 || Boolean(turn)} onClick={() => flip(-1)}><ChevronLeft size={18} /> Previous</button>
      <span className="book-controls-place">
        {/* Shown only in the phone reader, where the toolbar is hidden. */}
        <button type="button" className="book-controls-index" disabled={Boolean(turn)} onClick={() => navigate('contents-0')}><List size={14} /> {labels?.index ?? 'Index'}</button>
        <span aria-live="polite">{label}</span>
      </span>
      <button type="button" aria-label={spread >= last ? 'Back to the cover' : 'Next pages'} disabled={Boolean(turn)} onClick={() => flip(1)}>{spread >= last ? 'Cover' : 'Next'} <ChevronRight size={18} /></button>
    </div>
  </section>
}
