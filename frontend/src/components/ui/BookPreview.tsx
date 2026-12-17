import { lazy, Suspense, useEffect, useRef, useState, type CSSProperties, type HTMLAttributes, type MouseEvent, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { ArrowUpRight, X } from 'lucide-react'

import { BookCover } from './BookCover'
import { SkeletonGrid } from './Skeleton'
import './personalBook.css'

const ExerciseBook = lazy(() => import('../../pages/ExerciseBook').then((module) => ({ default: module.ExerciseBook })))
const RecipeBook = lazy(() => import('../../pages/RecipeBook').then((module) => ({ default: module.RecipeBook })))
const JournalBook = lazy(() => import('../../pages/JournalBook').then((module) => ({ default: module.JournalBook })))
const WeeklyLetterBook = lazy(() => import('../../pages/Feed').then((module) => ({ default: module.WeeklyLetterBook })))

export type BookKind = 'exercise' | 'recipe' | 'journal' | 'newspaper'

const COLLECTION = {
  exercise: { label: 'Exercise book', title: 'The art of movement', subtitle: 'A field guide to a stronger you.', component: ExerciseBook },
  recipe: { label: 'Recipe book', title: 'Made in my kitchen', subtitle: 'Favourite flavours. Your own recipes.', component: RecipeBook },
  journal: { label: 'Journal', title: 'Days worth keeping', subtitle: 'The small things. Your own words.', component: JournalBook },
  newspaper: { label: 'Weekly letter', title: 'The Weekly Letter', subtitle: 'Your week, reported.', component: WeeklyLetterBook },
}

const READER_THEME: Record<BookKind, string> = { exercise: 'training', recipe: 'nutrition', journal: 'lifestyle', newspaper: 'feed' }

/** A folded broadsheet for the shelf: nameplate, a headline and columns of type. */
function NewspaperMiniature() {
  return <div className="news-mini" aria-hidden>
    <div className="news-mini-ears"><span>Vol. I</span><span>Sunday edition</span></div>
    <p className="news-mini-title">The Weekly Letter</p>
    <div className="news-mini-strip"><span>Your week, reported</span><span>Neural Log</span></div>
    <p className="news-mini-headline">A week worth reading about</p>
    <div className="news-mini-body">
      <div className="news-mini-columns">{Array.from({ length: 2 }, (_, column) => <div key={column}>{Array.from({ length: 7 }, (_, line) => <i key={line} style={{ width: `${[100, 92, 97, 88, 100, 76, 94][(line + column * 3) % 7]}%` }} />)}</div>)}</div>
      <svg viewBox="0 0 100 60" className="news-mini-chart"><path d="M4 50 L22 38 L38 42 L56 24 L72 30 L96 12" /><path d="M4 56 H96" className="news-mini-axis" /></svg>
    </div>
    <div className="news-mini-columns news-mini-foot">{Array.from({ length: 3 }, (_, column) => <div key={column}>{Array.from({ length: 4 }, (_, line) => <i key={line} style={{ width: `${[96, 84, 100, 70][(line + column) % 4]}%` }} />)}</div>)}</div>
  </div>
}

interface BookPreviewProps {
  kind: BookKind
  className?: string
  style?: CSSProperties
  /** Hide the label under the cover, where the cover sits in a fan rather than on a shelf. */
  caption?: boolean
  /** Return false to keep the book shut, e.g. a first tap on a touch screen that only reveals it. */
  beforeOpen?: (event: MouseEvent<HTMLButtonElement>) => boolean
  /** Pointer and focus handlers for the fan on Home. */
  revealHandlers?: Pick<HTMLAttributes<HTMLButtonElement>, 'onPointerEnter' | 'onPointerDown' | 'onFocus'>
}

export function BookPreview({ kind, className, style, caption = true, beforeOpen, revealHandlers }: BookPreviewProps) {
  const book = COLLECTION[kind]
  const Reader = book.component
  const dialog = useRef<HTMLDialogElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const [open, setOpen] = useState(false)
  const [visited, setVisited] = useState(false)
  const [origin, setOrigin] = useState({ x: 0, y: 0 })

  useEffect(() => {
    if (!open) return
    const reader = dialog.current
    const cover = trigger.current
    const previous = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    reader?.showModal()
    return () => {
      reader?.close()
      document.body.style.overflow = previous
      cover?.focus({ preventScroll: true })
    }
  }, [open])

  return <>
    <button ref={trigger} type="button" className={`book-preview personal-book book-${kind}${className ? ` ${className}` : ''}`} style={style} aria-label={`Open ${book.label}`} aria-haspopup="dialog" {...revealHandlers} onClick={(event) => {
      if (beforeOpen && !beforeOpen(event)) return
      const bounds = trigger.current?.getBoundingClientRect()
      if (bounds) setOrigin({ x: bounds.x + bounds.width / 2 - window.innerWidth / 2, y: bounds.y + bounds.height / 2 - window.innerHeight / 2 })
      setVisited(true)
      setOpen(true)
    }}>
      <div className="book-miniature">{kind === 'newspaper' ? <NewspaperMiniature /> : <BookCover kind={kind} title={book.title} subtitle={book.subtitle} />}</div>
      {caption && <span className="book-preview-caption">{book.label}<ArrowUpRight size={15} aria-hidden /></span>}
    </button>
    {visited && createPortal(<dialog ref={dialog} className="book-reader" aria-label={book.label} data-page-theme={READER_THEME[kind]}
      style={{ '--reader-x': `${origin.x}px`, '--reader-y': `${origin.y}px` } as CSSProperties}
      onKeyDownCapture={(event) => {
        if (event.key === 'Escape' && dialog.current?.querySelector('[role="dialog"]')) event.preventDefault()
      }}
      onClick={(event) => {
        if ((event.target as HTMLElement).closest('a[href^="/"]')) setOpen(false)
      }}
      onCancel={(event) => {
        event.preventDefault()
        if (!dialog.current?.querySelector('[role="dialog"]')) setOpen(false)
      }}>
      <div className="book-reader-bar"><span>Your personal collection</span><button type="button" onClick={() => setOpen(false)} aria-label="Close book"><X size={18} /><span className="book-reader-close-label">Close book</span></button></div>
      <div className="book-reader-content"><Suspense fallback={<SkeletonGrid />}><Reader /></Suspense></div>
    </dialog>, document.body)}
  </>
}

export function BookWorkspace({ kind, children, badge }: { kind: BookKind; children: ReactNode; badge?: ReactNode }) {
  return <div className="book-workspace relative"><div className="min-w-0">{children}</div><BookPreview kind={kind} />
    {badge && <div className="absolute right-3 top-3 z-10">{badge}</div>}</div>
}
