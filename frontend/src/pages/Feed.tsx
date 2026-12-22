import { useEffect, useMemo, useRef, useState } from 'react'
import { ArrowUpRight, Newspaper, RefreshCw, Sparkles } from 'lucide-react'
import { Link, useSearchParams } from 'react-router'

import { useFeedPosts, useWriteWeeklyPost } from '../api/feed'
import type { WeeklyFeedDay, WeeklyPost } from '../api/types'
import { TrendChart } from '../components/charts'
import { PageHeader } from '../components/layout/PageHeader'
import { Button } from '../components/ui/Button'
import { BOOK_END_IDS } from '../components/ui/bookEnds'
import { PersonalBook, type BookPage } from '../components/ui/PersonalBook'
import { QueryBoundary } from '../components/ui/QueryBoundary'
import { SkeletonGrid } from '../components/ui/Skeleton'
import { fullDate, monthDay, monthYear, shiftISO, shortDate, todayISO } from '../lib/date'
import type { Accent } from '../navigation'
import './feed.css'

const PAPER = 'The Weekly Letter'

const METRICS: { key: keyof WeeklyFeedDay; label: string; unit: string; accent: Accent }[] = [
  { key: 'protein_g', label: 'Protein', unit: ' g', accent: 'lifestyle' },
  { key: 'calories', label: 'Calories', unit: ' kcal', accent: 'lifestyle' },
  { key: 'sets', label: 'Training', unit: ' sets', accent: 'fitness' },
  { key: 'sleep_minutes', label: 'Sleep', unit: ' min', accent: 'recovery' },
  { key: 'steps', label: 'Steps', unit: ' steps', accent: 'learning' },
  { key: 'water_ml', label: 'Water', unit: ' ml', accent: 'lifestyle' },
  { key: 'study_minutes', label: 'Learning', unit: ' min', accent: 'learning' },
]

const frontId = (post: WeeklyPost) => `edition-${post.week_end}`
/** `?edition=2026-12-20`: the week a letter email links to (email_letter.letter_url). */
const EDITION_PARAM = /^\d{4}-\d{2}-\d{2}$/
const insideId = (post: WeeklyPost) => `edition-${post.week_end}-inside`
const written = (post: WeeklyPost) => new Date(`${post.generated_at.replace(' ', 'T')}Z`)

function readingMinutes(report: WeeklyPost['report']) {
  const words = [report.summary, ...report.strengths.map((item) => item.body), ...report.opportunities.map((item) => item.body), ...report.next_steps.map((item) => item.body)]
    .join(' ').split(/\s+/).length
  return Math.max(1, Math.ceil(words / 200))
}

function Dateline({ post, number }: { post: WeeklyPost; number: number }) {
  return <div className="np-dateline">
    <span>No. {number}</span>
    <time dateTime={post.week_end}>Week of {monthDay(post.snapshot.start)} – {fullDate(post.week_end)}</time>
    <span>Private edition</span>
  </div>
}

/** The cover: the paper's nameplate, with the latest headline as the lead teaser. */
function Nameplate({ editions, onOpen }: { editions: WeeklyPost[]; onOpen: (id: string) => void }) {
  const latest = editions.at(-1)
  const earlier = editions.slice(-4, -1).reverse()
  return <div className="np-cover">
    <div className="np-cover-ears"><span>Vol. I</span><span>Sunday edition</span></div>
    <p className="np-cover-title">{PAPER}</p>
    <p className="np-cover-motto">Your week, reported from the days you recorded.</p>
    <div className="np-cover-strip">
      <span>{editions.length} {editions.length === 1 ? 'edition' : 'editions'}</span>
      <span>{latest ? `Latest: ${fullDate(latest.week_end)}` : 'First edition coming soon'}</span>
    </div>
    {latest && <div className="np-cover-lead">
      <p className="np-kicker">This week’s lead</p>
      <p className="np-cover-headline">{latest.report.title}</p>
      <p className="np-cover-deck">{latest.report.summary}</p>
      <button type="button" className="np-cover-open" onClick={() => onOpen(frontId(latest))}>Read the latest edition <ArrowUpRight size={14} aria-hidden /></button>
    </div>}
    {earlier.length > 0 && <div className="np-cover-more">
      <p className="np-kicker">Also in the archive</p>
      {earlier.map((post) => <button type="button" key={post.id} onClick={() => onOpen(frontId(post))}>
        <span>{monthDay(post.week_end)}</span>{post.report.title}
      </button>)}
    </div>}
  </div>
}

/** The back page: the next edition's date, the mark, and the end of the paper. */
function BackPage({ editions }: { editions: number }) {
  const today = todayISO()
  // Filed at 8 AM on Sunday: after that, the next one is a week away.
  const sunday = (7 - new Date(`${today}T12:00:00`).getDay()) % 7
  const untilSunday = sunday === 0 && new Date().getHours() >= 8 ? 7 : sunday
  const next = shiftISO(today, untilSunday)
  return <div className="np-back">
    <div className="np-cover-ears"><span>Vol. I</span><span>Back page</span></div>
    <p className="np-back-flag">{PAPER}</p>
    <div className="np-cover-strip"><span>{editions} {editions === 1 ? 'edition' : 'editions'} filed</span><span>Next: {untilSunday ? fullDate(next) : 'this morning at 8'}</span></div>
    <div className="np-back-lead">
      <p className="np-kicker">Coming next Sunday</p>
      <p className="np-back-headline">Next week’s letter is being written.</p>
      <p className="np-back-deck">Every Sunday at 8 AM your time, Pulse reads the week you just finished and files a new edition. The more of your days you record, the more it has to report.</p>
    </div>
    <div className="np-back-sign">
      <span className="np-back-mark" aria-hidden />
      <p>Neural Log</p>
      <span>Track what you actually did.</span>
    </div>
    <p className="np-back-end">— End of this edition —</p>
  </div>
}

function FrontPage({ post, number }: { post: WeeklyPost; number: number }) {
  const [metricIndex, setMetricIndex] = useState(0)
  const metric = METRICS[metricIndex]
  const report = post.report
  const recorded = post.snapshot.days.some((day) => day.sessions || day.study_minutes ||
    [day.calories, day.sleep_minutes, day.water_ml, day.steps, day.mood].some((value) => value !== null))
  return <article className="np-page" aria-label={report.title}>
    <Dateline post={post} number={number} />
    <p className="np-kicker">Personal progress · Weekly perspective</p>
    <h2 className="np-headline">{report.title}</h2>
    <p className={`np-deck ${report.summary.length > 320 ? 'np-deck-columns' : ''}`}>{report.summary}</p>
    <div className="np-byline">
      {post.source === 'template'
        ? <span><Newspaper size={12} aria-hidden /> From the editor’s desk · printed from your records, no AI</span>
        : <span><Sparkles size={12} aria-hidden /> By Pulse, your AI assistant</span>}
      <span>{readingMinutes(report)} min read</span>
    </div>
    {!recorded ? <p className="np-figure np-figure-empty">No numbers to chart this week. They will be here once something is recorded.</p> : <>
    <figure className="np-figure">
      <figcaption><span>Your week in numbers</span><em>{metric.label}, {monthDay(post.snapshot.start)} – {monthDay(post.week_end)}</em></figcaption>
      <div className="np-chips" role="group" aria-label="Chart metric">
        {METRICS.map((item, index) => <button type="button" key={item.key} aria-pressed={index === metricIndex} onClick={() => setMetricIndex(index)}>{item.label}</button>)}
      </div>
      <TrendChart
        data={post.snapshot.days.map((day) => ({
          label: shortDate(day.date),
          value: metric.key === 'sets' && !day.sessions ? null : typeof day[metric.key] === 'number' ? day[metric.key] as number : null,
        }))}
        name={metric.label} unit={metric.unit} accent={metric.accent} height={150}
      />
    </figure>
    <details className="np-record">
      <summary>View recorded data</summary>
      <div className="np-record-table" data-no-turn>
        <table>
          <caption>Snapshot used for this review. A dash means no observation.</caption>
          <thead><tr>{['Day', 'kcal', 'Protein (g)', 'Sleep (min)', 'Steps', 'Water (ml)', 'Sets'].map((heading) => <th scope="col" key={heading}>{heading}</th>)}</tr></thead>
          <tbody>{post.snapshot.days.map((day) => <tr key={day.date}>
            <th scope="row">{shortDate(day.date)}</th>
            {[day.calories, day.protein_g, day.sleep_minutes, day.steps, day.water_ml, day.sessions ? day.sets : null].map((value, index) => <td key={index}>{value?.toLocaleString() ?? '—'}</td>)}
          </tr>)}</tbody>
        </table>
      </div>
    </details>
    </>}
  </article>
}

function InsidePage({ post, number }: { post: WeeklyPost; number: number }) {
  const write = useWriteWeeklyPost()
  const report = post.report
  return <div className="np-page">
    <Dateline post={post} number={number} />
    <p className="np-section-head">Analysis</p>
    <div className="np-columns">
      <section>
        <h3 className="np-column-title">What’s working</h3>
        {report.strengths.map((item, index) => <div className="np-story" key={index}><h4>{item.title}</h4><p>{item.body}</p></div>)}
      </section>
      <section>
        <h3 className="np-column-title">Room to grow</h3>
        {report.opportunities.map((item, index) => <div className="np-story" key={index}><h4>{item.title}</h4><p>{item.body}</p></div>)}
      </section>
    </div>
    <p className="np-section-head">Take one small step</p>
    <ol className="np-steps">
      {report.next_steps.map((item, index) => <li key={index}>
        <span className="np-step-number">{index + 1}</span>
        <div>
          <Link to={`/${item.workspace}`} className="np-step-title">{item.title} <ArrowUpRight size={13} aria-hidden /></Link>
          <p>{item.body}</p>
          <span className="np-step-desk">Open {item.workspace}</span>
        </div>
      </li>)}
    </ol>
    <p className="np-note">{report.coverage_note}</p>
    <div className="np-colophon">
      <time dateTime={written(post).toISOString()}>Written {written(post).toLocaleDateString()}</time>
      <button type="button" disabled={write.isPending} onClick={() => write.mutate({ end: post.week_end, refresh: true })}>
        <RefreshCw size={12} className={write.isPending ? 'animate-spin' : ''} aria-hidden />{write.isPending ? 'Updating review…' : 'Update with latest logs'}
      </button>
      {write.error && <p role="alert">{write.error.message}</p>}
    </div>
  </div>
}

function EditorsDesk() {
  return <div className="np-page np-desk">
    <p className="np-section-head">From the editor’s desk</p>
    <p className="np-desk-lead">Reflect. Adjust. Repeat.</p>
    <p>Every Sunday at 8 AM your time, Pulse reads your week from Monday on and files one edition. Each one is kept here, in order, for you to turn back through.</p>
    <p>Reviews use your recorded activity, with the previous week for context. Personal journal text stays out of the paper.</p>
  </div>
}

function WeeklyPaper({ posts, active, onActive }: { posts: WeeklyPost[]; active: string | null; onActive: (id: string) => void }) {
  const editions = useMemo(() => [...posts].sort((a, b) => a.week_end.localeCompare(b.week_end)), [posts])
  const pages = useMemo<BookPage[]>(() => {
    // Every edition is one spread: front page on the left, inside page on the
    // right. On a wide screen a spread starts on an odd leaf (the cover is 0),
    // so when the contents run to an odd number of pages, the editor's desk
    // takes the slot that keeps each front page on the left.
    const contents = Math.max(1, Math.ceil(editions.length / 10))
    const desk: BookPage[] = contents % 2 === 1
      ? [{ id: 'desk', title: 'From the editor’s desk', chapter: 'About this paper', content: <EditorsDesk />, bare: true, listed: false }]
      : []
    return [...desk, ...editions.flatMap((post, index) => [
      { id: frontId(post), title: post.report.title, chapter: monthYear(post.week_end), content: <FrontPage post={post} number={index + 1} />, bare: true },
      { id: insideId(post), title: `${post.report.title}, continued`, chapter: monthYear(post.week_end), content: <InsidePage post={post} number={index + 1} />, bare: true, listed: false },
    ])]
  }, [editions])
  const latest = editions.at(-1)
  // Open on the newest edition; once the reader turns a page, follow them.
  const known = active !== null && (active === 'cover' || active.startsWith('contents-') || BOOK_END_IDS.includes(active) || pages.some((page) => page.id === active))
  const current = known ? active : latest ? frontId(latest) : 'cover'
  return <PersonalBook
    title={PAPER} subtitle="Your week, reported" kind="newspaper" pages={pages}
    activeId={current} onPageChange={onActive}
    cover={<Nameplate editions={editions} onOpen={onActive} />}
    back={<BackPage editions={editions.length} />}
    labels={{ cover: 'Front page', index: 'Editions', contents: 'Editions', hint: 'Drag a page · swipe to turn', back: 'Back page', endpaper: 'Room for next week’s news.' }}
    emptyIndex="Your first edition will be filed on Sunday."
  />
}

/** The paper on its own, for the Library's reader. Writing reviews stays on the Feed. */
export function WeeklyLetterBook() {
  const feed = useFeedPosts()
  const [active, setActive] = useState<string | null>(null)
  return <QueryBoundary query={feed} loading={<SkeletonGrid />}>{(response) => response.posts.length
    ? <WeeklyPaper posts={response.posts} active={active} onActive={setActive} />
    : <div className="rounded-2xl border border-line bg-surface-card p-8 text-center">
        <Newspaper size={32} className="mx-auto text-brand" />
        <h2 className="mt-5 font-serif text-2xl text-ink">The first edition is on its way.</h2>
        <p className="mx-auto mt-3 max-w-md text-label leading-7 text-ink-muted">A new edition is filed every Sunday at 8 AM your time, from the days you recorded.</p>
        <Link to="/feed" className="mt-5 inline-block text-label text-brand">Open the Feed →</Link>
      </div>}
  </QueryBoundary>
}

export function Feed() {
  const feed = useFeedPosts()
  const write = useWriteWeeklyPost()
  const attempted = useRef<string | null>(null)
  const [selectedEnd, setSelectedEnd] = useState('')
  const [active, setActive] = useState<string | null>(null)
  const [params, setParams] = useSearchParams()
  const data = feed.data
  // An email's link names one edition. Open it when the paper has it; once the
  // reader turns a page, their page wins. If it is not in the paper (never
  // written, or from before the account), say so and show the latest instead.
  const asked = params.get('edition')
  const requested = asked && EDITION_PARAM.test(asked) ? asked : null
  const found = requested ? data?.posts.find((post) => post.week_end === requested) : undefined
  const opening = active ?? (found ? frontId(found) : null)
  const missing = Boolean(requested && data && !found && !write.isPending && data.posts.length > 0)
  useEffect(() => {
    if (!data?.configured || !data.has_data || write.isPending || attempted.current === data.latest_week_end || data.posts.some((post) => post.week_end === data.latest_week_end)) return
    attempted.current = data.latest_week_end
    write.mutate({ end: data.latest_week_end })
  }, [data, write])

  function writeWeek(end: string) {
    write.mutate({ end }, { onSuccess: (post) => setActive(frontId(post)) })
  }

  return <>
    <PageHeader title="The weekly letter" illustration="feed" description="Your private paper. A new edition arrives every Sunday at 8 AM your time, written from the days you recorded." icon={Sparkles} accent="brand" />
    <QueryBoundary query={feed} loading={<SkeletonGrid />}>{(response) => <div className="mx-auto max-w-6xl space-y-6">
      {missing && requested && <div role="status" data-testid="edition-missing" className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-line bg-surface-card p-4 text-label text-ink-muted">
        <span>The edition for the week ending {fullDate(requested)} isn’t in your paper, so here is the latest.</span>
        <button type="button" className="text-brand" onClick={() => setParams({}, { replace: true })}>Dismiss</button>
      </div>}
      {write.isPending && <div role="status" className="flex items-center gap-3 rounded-xl border border-brand/30 bg-brand-muted/30 p-5 text-label text-ink"><Sparkles size={18} className="animate-pulse text-brand" />Your weekly review is being written…</div>}
      {write.error && <div role="alert" className="rounded-xl border border-line p-5 text-meta text-ink-muted"><p>{write.error.message}</p><button type="button" className="mt-3 text-brand" onClick={() => writeWeek(selectedEnd || response.latest_week_end)}>Try again</button></div>}
      {response.posts.length === 0 && !write.isPending
        ? <div className="rounded-2xl border border-line bg-surface-card p-8 text-center"><Newspaper size={32} className="mx-auto text-brand" /><h2 className="mt-5 font-serif text-2xl text-ink">Your first edition is taking shape.</h2><p className="mx-auto mt-3 max-w-md text-label leading-7 text-ink-muted">{!response.configured ? 'AI weekly reviews will be available when Pulse is configured. Your daily logs are ready whenever you are.' : !response.has_data ? 'Record meals, movement, sleep, or learning. Your first edition is written for you on the Sunday morning after a week with recorded activity.' : 'Your first weekly review brings your recorded days together.'}</p><Link to="/today" className="mt-5 inline-block text-label text-brand">Go to today’s log →</Link></div>
        : response.posts.length > 0 && <WeeklyPaper posts={response.posts} active={opening} onActive={setActive} />}
      {response.configured && <div className="np-desk-bar">
        <label>Review a week ending Sunday
          <input aria-label="Review week ending" type="date" min="2000-01-02" step={7} max={response.latest_week_end} value={selectedEnd || response.latest_week_end} onChange={(event) => setSelectedEnd(event.target.value)} />
        </label>
        <Button icon={Sparkles} disabled={write.isPending} onClick={() => writeWeek(selectedEnd || response.latest_week_end)}>Write review</Button>
        <Link to="/analytics" className="np-desk-link">Explore all analytics <ArrowUpRight size={14} aria-hidden /></Link>
      </div>}
    </div>}</QueryBoundary>
  </>
}
