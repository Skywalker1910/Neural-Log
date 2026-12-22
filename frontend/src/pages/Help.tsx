import { useDeferredValue, useId, useMemo, useState, type ReactNode } from 'react'
import { Link } from 'react-router'
import {
  ArrowRight,
  ArrowUpRight,
  CalendarCheck,
  ChevronDown,
  CircleHelp,
  Compass,
  History,
  LayoutGrid,
  Mail,
  MessageCircleQuestion,
  Play,
  Plug,
  Search,
  Send,
  ShieldCheck,
  Sparkles,
  Trophy,
  X,
  type LucideIcon,
} from 'lucide-react'

import { useAssistantState } from '../api/queries'
import { PageHeader } from '../components/layout/PageHeader'
import { startTour } from '../components/tour/tourBus'
import { Button } from '../components/ui/Button'
import { Card } from '../components/ui/Card'
import { EmptyState } from '../components/ui/EmptyState'
import { Reveal, RevealGroup } from '../components/ui/Reveal'
import { openAssistant } from '../lib/assistantBus'
import { cn } from '../lib/cn'
import { accentText, type Accent } from '../navigation'

/*
  Help: every answer on one searchable page, grouped by area.

  The answers are plain strings, not JSX, so the search can read them. A topic
  can carry a "Try it" link into the app and, for Pulse, example messages that
  open Pulse with that message only when the person presses Send.
*/

interface Topic {
  id: string
  question: string
  answer: string[]
  /** Deep links into the app: where to try what the answer describes. */
  tryIt?: { label: string; to: string }[]
  /** Example Pulse messages, each with its own Send button. */
  examples?: string[]
  /** Renders a "Replay the tour" button. */
  replay?: boolean
  /** A link to the privacy policy (a server page, so a plain <a>). */
  privacy?: boolean
}

interface Group {
  id: string
  title: string
  subtitle: string
  icon: LucideIcon
  accent: Accent
  topics: Topic[]
}

const PULSE_EXAMPLES = [
  'I had oats and a coffee for breakfast',
  'Slept 7 hours, woke up at 6:30',
  'Bench press 3 sets of 8 at 60 kg',
  'Studied Spanish for 45 minutes',
  'How has my sleep been this month?',
  'Make me a study plan.',
]

const GROUPS: Group[] = [
  {
    id: 'getting-started',
    title: 'Getting started',
    subtitle: 'The first few minutes',
    icon: Compass,
    accent: 'brand',
    topics: [
      {
        id: 'what-is',
        question: 'What is Neural Log?',
        answer: [
          'A personal log for training, nutrition, sleep, study and goals. What you record turns into XP, levels, attribute scores and a weekly letter, so you can see how your days add up.',
        ],
      },
      {
        id: 'where-to-start',
        question: 'Where do I start?',
        answer: [
          'Finish setup first: your height, weight and targets are what every score is measured against. Then make the daily check-in a habit. Everything else is optional and can come later.',
        ],
        tryIt: [{ label: 'Finish setup', to: '/welcome' }, { label: 'Check in today', to: '/today' }],
      },
      {
        id: 'tour',
        question: 'Can I see the walkthrough again?',
        answer: [
          'Yes. Replay it any time. Every step can be skipped, and Escape ends it.',
          'A few steps have you try things for real: check in, log something with Pulse, open History and Achievements, and check your time zone. What you do there is saved to your real log, and each step shows how to undo it.',
        ],
        replay: true,
      },
    ],
  },
  {
    id: 'check-in',
    title: 'The daily check-in',
    subtitle: 'One minute a day',
    icon: CalendarCheck,
    accent: 'discipline',
    topics: [
      {
        id: 'what-check-in',
        question: 'What is the check-in?',
        answer: [
          'A short survey about your day on Today. Answer the cards (or switch to the list view) and press Save. It pays XP and keeps your streak going.',
        ],
        tryIt: [{ label: 'Open Today', to: '/today' }],
      },
      {
        id: 'check-in-chat',
        question: 'Can I check in by talking instead?',
        answer: [
          'Yes. On Today, press "Check in by chat" and Pulse walks you through the same questions in a conversation. You still review the answers before anything is saved.',
        ],
        tryIt: [{ label: 'Open Today', to: '/today' }],
      },
      {
        id: 'missed-day',
        question: 'I forgot to check in yesterday. Can I still?',
        answer: [
          'Yes, for a week. Days from the last seven days can be filled in or corrected. After that a day locks, so your streaks and scores stay honest.',
        ],
        tryIt: [{ label: 'See your check-ins', to: '/history/checkins' }],
      },
    ],
  },
  {
    id: 'workspaces',
    title: 'Workspaces',
    subtitle: 'Where the details live',
    icon: LayoutGrid,
    accent: 'fitness',
    topics: [
      {
        id: 'training',
        question: 'Training',
        answer: ['Log workouts set by set, save routines you repeat, and browse the exercise library. Personal bests and volume show up as you go.'],
        tryIt: [{ label: 'Open Training', to: '/training' }],
      },
      {
        id: 'nutrition',
        question: 'Nutrition',
        answer: ['Log meals from your inventory and the food library, build recipes and dishes, and see your day against your calorie and protein targets.'],
        tryIt: [{ label: 'Open Nutrition', to: '/nutrition' }],
      },
      {
        id: 'lifestyle',
        question: 'Lifestyle and journal',
        answer: ['Sleep, steps, water and mood, plus a private journal. Sleep and schedule feed your Recovery score.'],
        tryIt: [{ label: 'Open Lifestyle', to: '/lifestyle' }],
      },
      {
        id: 'learning',
        question: 'Learning',
        answer: ['Track study sessions by area and topic, and follow study plans. Pulse can draft a plan for you.'],
        tryIt: [{ label: 'Open Learning', to: '/learning' }],
      },
      {
        id: 'goals',
        question: 'Goals, tasks and habits',
        answer: ['Set goals with milestones, keep a task list, and build habits. Goals are plans rather than records, so they never lock.'],
        tryIt: [{ label: 'Open Goals', to: '/goals' }],
      },
      {
        id: 'library-feed',
        question: 'Library and Feed',
        answer: ['Library keeps your recipe, exercise and journal books. Feed is where your weekly letter arrives every Sunday.'],
        tryIt: [{ label: 'Open Library', to: '/library' }, { label: 'Open Feed', to: '/feed' }],
      },
    ],
  },
  {
    id: 'pulse',
    title: 'Pulse',
    subtitle: 'Your assistant',
    icon: Sparkles,
    accent: 'brand',
    topics: [
      {
        id: 'pulse-what',
        question: 'What can Pulse do?',
        answer: [
          'Log meals, sleep, workouts, study sessions, tasks and habits from plain words or a photo of your plate or a nutrition label. It also answers questions about what you have logged and can draft study plans.',
          'Open it with the "Ask Pulse" button in the corner of any page.',
        ],
      },
      {
        id: 'pulse-examples',
        question: 'Example messages to try',
        answer: ['Press Send next to one to open Pulse with it. Nothing is sent until you press, and nothing is saved until you press Save on the card Pulse shows you.'],
        examples: PULSE_EXAMPLES,
      },
      {
        id: 'pulse-saving',
        question: 'Does Pulse save things by itself?',
        answer: [
          'No. Pulse prepares the change and shows it as a card. You can edit it, then press Save. Every change it makes has an Undo, and it cannot touch days that have locked.',
        ],
      },
      {
        id: 'pulse-memory',
        question: 'What does Pulse remember about me?',
        answer: [
          'Short notes like "vegetarian" or "trains before work", so you do not have to repeat yourself. Pulse suggests them and you decide which to keep. You can edit, pin or delete any of them, or forget everything.',
        ],
        tryIt: [{ label: 'What Pulse remembers', to: '/settings/memory' }],
      },
      {
        id: 'pulse-notes',
        question: 'Why did Pulse leave me a note?',
        answer: [
          'Pulse can speak first: a morning brief, or a nudge when a streak is about to end. You choose which notes you get, and whether they come as phone notifications, in Settings.',
          'Notes do not pile up. One about a day, like the morning brief, goes when that day ends; the panel shows the few that matter most, and dismissing one lets the next in.',
        ],
        tryIt: [{ label: 'Open Settings', to: '/settings?zone=pulse' }],
      },
    ],
  },
  {
    id: 'progress',
    title: 'Achievements and XP',
    subtitle: 'How progress is counted',
    icon: Trophy,
    accent: 'discipline',
    topics: [
      {
        id: 'xp',
        question: 'How do I earn XP?',
        answer: [
          'Checking in and logging earn XP, and checking in on consecutive days builds a streak bonus. XP adds up to levels, shown at the top of every page.',
        ],
        tryIt: [{ label: 'See your progress', to: '/achievements' }],
      },
      {
        id: 'achievements',
        question: 'How do achievements work?',
        answer: [
          'Achievements unlock for milestones, from your first check-in to long streaks, and each one pays XP. Locked ones show how close you are.',
        ],
        tryIt: [{ label: 'Open Achievements', to: '/achievements' }],
      },
      {
        id: 'leaderboard',
        question: 'Who sees me on the leaderboard?',
        answer: [
          'Other members of this Neural Log see your username and XP total, and nothing else. You can hide yourself from it in Settings.',
        ],
        tryIt: [{ label: 'Open Settings', to: '/settings?zone=account' }],
      },
    ],
  },
  {
    id: 'history',
    title: 'History and the 7-day lock',
    subtitle: 'Your record, kept honest',
    icon: History,
    accent: 'recovery',
    topics: [
      {
        id: 'history-where',
        question: 'Where is everything I logged?',
        answer: ['History lists every check-in, workout, meal and study session. Each workspace also has a "See all" link that opens its part of History.'],
        tryIt: [{ label: 'Open History', to: '/history/checkins' }],
      },
      {
        id: 'lock',
        question: 'Why can\'t I edit an old day?',
        answer: [
          'A logged day can be corrected for a week, then it locks. Your scores, streaks and XP are computed from your history, so rewriting last month would rewrite them too. The lock applies to Pulse and connected apps as well. Goals and tasks never lock.',
        ],
      },
    ],
  },
  {
    id: 'connected-apps',
    title: 'Connected apps',
    subtitle: 'Claude and ChatGPT',
    icon: Plug,
    accent: 'learning',
    topics: [
      {
        id: 'apps-what',
        question: 'Can I use Neural Log from Claude or ChatGPT?',
        answer: [
          'Yes. Copy the connector address from Settings and add it as a custom connector. You sign in to Neural Log and approve the app, and it can then read and log for your account only.',
          'Claude allows a custom connector on any plan. In ChatGPT, custom connectors are added by an admin of a Business, Enterprise or Edu workspace.',
        ],
        tryIt: [{ label: 'Open Settings', to: '/settings?zone=apps' }],
      },
      {
        id: 'apps-control',
        question: 'How do I disconnect an app or undo what it did?',
        answer: [
          'Settings lists your connected apps and the recent changes they made, each with Undo. Disconnecting stops the app straight away. Changing your password disconnects every app.',
        ],
        tryIt: [{ label: 'Open Settings', to: '/settings?zone=apps' }],
      },
    ],
  },
  {
    id: 'email',
    title: 'Email',
    subtitle: 'What arrives, and what you choose',
    icon: Mail,
    accent: 'brand',
    topics: [
      {
        id: 'email-what',
        question: 'What email does Neural Log send?',
        answer: [
          'Each kind comes from its own address, so you can tell them apart in your inbox: hello@ for confirming your address and the welcome, security@ for password resets and changes, update@ for notices about your account, letter@ for your weekly letter and news@ for product news.',
          'Your address is used for nothing else and never shared. Amazon SES, part of AWS, delivers the email.',
        ],
        privacy: true,
      },
      {
        id: 'email-confirm',
        question: 'Why confirm my email?',
        answer: [
          'A confirmed address is how you get back in if you forget your password, and nothing but the confirmation link is sent until you confirm it. The link lasts 24 hours. If it expired or never arrived, press Resend in Settings, or change the address there; changing it needs your password.',
        ],
        tryIt: [{ label: 'Open Settings', to: '/settings?zone=account' }],
      },
      {
        id: 'email-choices',
        question: 'Can I choose which emails I get?',
        answer: [
          'Yes. The weekly letter can be Off, Link only (the default: a short email with a link to read it in the app) or Full letter, which puts the letter, with your health and habit notes, in your inbox. Product news can be switched off, and every optional email has a one-click unsubscribe link.',
          'Account and security emails always come, because they are how you would notice someone else in your account.',
        ],
        tryIt: [{ label: 'Open Settings', to: '/settings?zone=account' }],
      },
    ],
  },
  {
    id: 'data',
    title: 'Your data and privacy',
    subtitle: 'Yours to keep or delete',
    icon: ShieldCheck,
    accent: 'lifestyle',
    topics: [
      {
        id: 'privacy',
        question: 'Who can see my data?',
        answer: [
          'You. Neural Log does not sell, rent or share your data with outside parties or applications for their own purposes. A few services process it on Neural Log\'s behalf: AWS hosts the app, OpenAI generates Pulse\'s replies, and your browser\'s push service delivers notifications you turn on. Apps you connect yourself see your data only after you approve them.',
        ],
        privacy: true,
      },
      {
        id: 'export',
        question: 'How do I get a copy of my data?',
        answer: ['Export it from Settings, any time.'],
        tryIt: [{ label: 'Open Settings', to: '/settings?zone=data' }],
      },
      {
        id: 'delete',
        question: 'How do I delete my account?',
        answer: [
          'From Settings. Your account closes straight away and stays recoverable for 30 days in case you change your mind. After that it is permanently deleted with everything in it.',
        ],
        tryIt: [{ label: 'Open Settings', to: '/settings?zone=data' }],
      },
      {
        id: 'cookies',
        question: 'Does Neural Log track me?',
        answer: ['No. There are two cookies, one to keep you signed in and one to protect your forms, and no ad or analytics trackers.'],
        privacy: true,
      },
    ],
  },
  {
    id: 'faq',
    title: 'FAQ',
    subtitle: 'Everything else',
    icon: MessageCircleQuestion,
    accent: 'goals',
    topics: [
      {
        id: 'phone',
        question: 'Does it work on my phone?',
        answer: ['Yes. Open it in your phone\'s browser and add it to your home screen to use it like an app, with notifications if you turn them on.'],
      },
      {
        id: 'password',
        question: 'I forgot my password.',
        answer: [
          'Press Forgot password? on the sign-in page and enter your username or email. If your address is confirmed, a link to choose a new one arrives within a few minutes and works for 30 minutes. Setting it signs you out everywhere and disconnects connected apps.',
          'No confirmed address? Ask the person who invited you to reset it. Once you are signed in, you can change your password in Settings.',
        ],
      },
      {
        id: 'invite',
        question: 'Can I invite a friend?',
        answer: ['Neural Log is invite-only. Ask the person who invited you for an invite code for your friend.'],
      },
      {
        id: 'weekly-letter',
        question: 'What is the weekly letter?',
        answer: ['Every Sunday, Neural Log writes a short letter about your week from what you logged. It arrives in Feed.'],
        tryIt: [{ label: 'Open Feed', to: '/feed' }],
      },
    ],
  },
]

function matches(topic: Topic, group: Group, query: string): boolean {
  if (!query) return true
  const haystack = [group.title, topic.question, ...topic.answer, ...(topic.examples ?? [])].join(' ').toLowerCase()
  return query.split(/\s+/).every((word) => haystack.includes(word))
}

function TopicItem({ topic, open, onToggle, pulseOn }: { topic: Topic; open: boolean; onToggle: () => void; pulseOn: boolean }) {
  const panelId = useId()
  return (
    <li className="border-b border-line last:border-b-0">
      <h3>
        <button
          type="button"
          onClick={onToggle}
          aria-expanded={open}
          aria-controls={panelId}
          className="flex w-full items-center justify-between gap-3 py-3 text-left text-label text-ink transition-colors hover:text-ink-muted"
        >
          <span>{topic.question}</span>
          <ChevronDown size={16} className={cn('shrink-0 text-ink-subtle transition-transform duration-200', open && 'rotate-180')} aria-hidden />
        </button>
      </h3>
      {open && (
        <div id={panelId} className="pb-4">
          {topic.answer.map((paragraph) => (
            <p key={paragraph} className="mt-1 text-label font-normal leading-relaxed text-ink-muted">{paragraph}</p>
          ))}

          {topic.examples && (
            <ul className="mt-3 space-y-1.5">
              {topic.examples.map((example) => (
                <li key={example} className="flex items-center justify-between gap-2 rounded-md border border-line bg-surface-base py-1.5 pl-3 pr-1.5">
                  <span className="min-w-0 text-meta text-ink">"{example}"</span>
                  {pulseOn && (
                    <Button size="sm" variant="ghost" icon={Send} aria-label={`Send to Pulse: ${example}`}
                            onClick={() => openAssistant({ kind: 'general', message: example })}>
                      Send
                    </Button>
                  )}
                </li>
              ))}
            </ul>
          )}

          {(topic.tryIt || topic.replay || topic.privacy) && (
            <div className="mt-3 flex flex-wrap gap-2">
              {topic.replay && (
                <Button size="sm" variant="primary" icon={Play} onClick={startTour}>Replay the tour</Button>
              )}
              {topic.tryIt?.map((link) => (
                <Link
                  key={link.to + link.label}
                  to={link.to}
                  className="inline-flex h-8 items-center gap-1.5 rounded-md border border-line px-3 text-meta text-ink transition-colors hover:border-line-strong hover:bg-surface-raised"
                >
                  {link.label} <ArrowRight size={13} aria-hidden />
                </Link>
              ))}
              {topic.privacy && (
                <a
                  href="/privacy"
                  className="inline-flex h-8 items-center gap-1.5 rounded-md border border-line px-3 text-meta text-ink transition-colors hover:border-line-strong hover:bg-surface-raised"
                >
                  Read the privacy policy <ArrowUpRight size={13} aria-hidden />
                </a>
              )}
            </div>
          )}
        </div>
      )}
    </li>
  )
}

function QuickCard({ icon: Icon, accent, title, body, children }: {
  icon: LucideIcon; accent: Accent; title: string; body: string; children: ReactNode
}) {
  return (
    <div className="flex h-full flex-col rounded-lg border border-line bg-surface-card p-5">
      <Icon size={20} className={accentText[accent]} aria-hidden />
      <h2 className="mt-3 text-section text-ink">{title}</h2>
      <p className="mt-1 flex-1 text-label font-normal text-ink-muted">{body}</p>
      <div className="mt-4">{children}</div>
    </div>
  )
}

export function Help() {
  const [query, setQuery] = useState('')
  const deferred = useDeferredValue(query.trim().toLowerCase())
  // Topics the person has tapped. Browsing, a tap opens; while searching every
  // match starts open, and a tap closes it.
  const [toggled, setToggled] = useState<Set<string>>(() => new Set())
  const assistant = useAssistantState()
  const pulseOn = Boolean(assistant.data?.configured)

  const results = useMemo(
    () => GROUPS
      .map((group) => ({ group, topics: group.topics.filter((topic) => matches(topic, group, deferred)) }))
      .filter(({ topics }) => topics.length > 0),
    [deferred],
  )
  const count = results.reduce((sum, { topics }) => sum + topics.length, 0)

  const toggle = (id: string) => setToggled((current) => {
    const next = new Set(current)
    if (next.has(id)) next.delete(id)
    else next.add(id)
    return next
  })

  return (
    <>
      <PageHeader
        title="Help"
        description="Answers, examples and a walkthrough. Search, or browse by area."
        icon={CircleHelp}
        illustration="identity"
      />

      <RevealGroup className="mt-6 flex flex-col gap-4" step={0.05}>
        <Reveal>
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <QuickCard icon={Play} accent="brand" title="Take the tour" body="A few minutes through Home, the check-in, Pulse, History and Settings, trying each for real. Skip any step.">
              <Button size="sm" variant="primary" icon={Play} onClick={startTour}>Replay the tour</Button>
            </QuickCard>
            <QuickCard icon={Sparkles} accent="learning" title="Talk to Pulse" body="Log your day in plain words. Example messages are under Pulse below.">
              <Button size="sm" icon={ArrowRight} iconPosition="end"
                      onClick={() => { setQuery(''); setToggled(new Set(['pulse-examples'])); document.getElementById('help-pulse')?.scrollIntoView({ block: 'start' }) }}>
                See examples
              </Button>
            </QuickCard>
            <QuickCard icon={Plug} accent="goals" title="Connect Claude or ChatGPT" body="Read and log from the assistant you already use, for your account only.">
              <Link to="/settings" className="inline-flex h-8 items-center gap-1.5 rounded-md border border-line bg-surface-raised px-3.5 text-meta font-medium text-ink hover:border-line-strong">
                Open Settings <ArrowRight size={14} aria-hidden />
              </Link>
            </QuickCard>
            <QuickCard icon={ShieldCheck} accent="lifestyle" title="Your data is yours" body="Never sold or shared with outside parties. Export or delete it whenever you like.">
              <a href="/privacy" className="inline-flex h-8 items-center gap-1.5 rounded-md border border-line bg-surface-raised px-3.5 text-meta font-medium text-ink hover:border-line-strong">
                Privacy policy <ArrowUpRight size={14} aria-hidden />
              </a>
            </QuickCard>
          </div>
        </Reveal>

        <Reveal>
          <div className="relative">
            <Search size={16} className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-ink-subtle" aria-hidden />
            <input
              type="search"
              value={query}
              onChange={(event) => { setQuery(event.target.value); setToggled(new Set()) }}
              placeholder="Search help: streak, lock, export, ChatGPT..."
              aria-label="Search help"
              className="h-11 w-full rounded-pill border border-line bg-surface-card pl-10 pr-10 text-label text-ink outline-none transition-colors placeholder:text-ink-subtle hover:border-line-strong focus:border-brand"
            />
            {query && (
              <button type="button" onClick={() => { setQuery(''); setToggled(new Set()) }} aria-label="Clear search"
                      className="absolute right-2 top-1/2 flex size-7 -translate-y-1/2 items-center justify-center rounded-pill text-ink-subtle hover:bg-surface-raised hover:text-ink">
                <X size={14} aria-hidden />
              </button>
            )}
          </div>
          <p className="sr-only" aria-live="polite">{deferred ? `${count} answer${count === 1 ? '' : 's'} found` : ''}</p>
        </Reveal>

        {results.length === 0 ? (
          <Card>
            <EmptyState icon={Search} title="No answers match" description="Try another word, or ask Pulse: it knows how the app works too." />
          </Card>
        ) : (
          <div className="grid items-start gap-4 lg:grid-cols-2">
            {results.map(({ group, topics }, index) => (
              <section key={group.id} id={`help-${group.id}`}
                // An odd one out at the end takes the whole row rather than leaving half of it empty.
                className={`min-w-0 scroll-mt-24${index === results.length - 1 && results.length % 2 === 1 ? ' lg:col-span-2' : ''}`} aria-labelledby={`help-${group.id}-title`}>
                <Card
                  title={<span id={`help-${group.id}-title`}>{group.title}</span>}
                  subtitle={group.subtitle}
                  icon={group.icon}
                  accent={group.accent}
                >
                  <ul>
                    {topics.map((topic) => (
                      <TopicItem
                        key={topic.id}
                        topic={topic}
                        // A search opens what it found; browsing opens what you tap.
                        open={deferred ? !toggled.has(topic.id) : toggled.has(topic.id)}
                        onToggle={() => toggle(topic.id)}
                        pulseOn={pulseOn}
                      />
                    ))}
                  </ul>
                </Card>
              </section>
            ))}
          </div>
        )}
      </RevealGroup>
    </>
  )
}
