import {
  CalendarCheck,
  CircleHelp,
  History,
  House,
  LayoutGrid,
  PartyPopper,
  Settings,
  Sparkles,
  Trophy,
  type LucideIcon,
} from 'lucide-react'

/**
 * The walkthrough, one entry per step.
 *
 * `targets` are `data-tour` ids on real elements, tried in order: the first one
 * that is actually visible gets the spotlight. That is how one step works on
 * both layouts - the sidebar is display:none on a phone, so a step aimed at
 * `nav-settings` falls through to `nav-more`, the bottom bar's More button. If
 * none is visible (Pulse switched off, say), the card shows centred instead.
 *
 * `route` navigates first, for a step whose element lives on another page.
 * Step ids are stored server-side as `last_step`, so keep them short slugs.
 */
export interface TourStep {
  id: string
  title: string
  body: string
  icon: LucideIcon
  targets?: string[]
  route?: string
  /** The interactive Pulse step, which renders a composer instead of plain text. */
  kind?: 'pulse'
}

export const PULSE_SAMPLES = [
  'I had oats and a coffee for breakfast',
  'Slept 7 hours, up at 6:30',
  'Read for 30 minutes before bed',
]

export const TOUR_STEPS: TourStep[] = [
  {
    id: 'welcome',
    title: 'Welcome to Neural Log',
    body: 'A two-minute look at the parts you will use every day. Skip a step, or the whole tour, whenever you like. Escape closes it.',
    icon: Sparkles,
  },
  {
    id: 'home',
    title: 'Home: your day at a glance',
    body: 'Home opens on today: whether you have checked in, your level and streak, your books, your character sheet and how your score is trending.',
    icon: House,
    route: '/',
    targets: ['home-today'],
  },
  {
    id: 'checkin',
    title: 'The daily check-in',
    body: 'One short survey a day, on Today. It takes a minute, pays XP and keeps your streak alive. Everything else builds on it.',
    icon: CalendarCheck,
    route: '/',
    targets: ['home-checkin'],
  },
  {
    id: 'workspaces',
    title: 'Your workspaces',
    body: 'Training, Nutrition, Lifestyle, Learning and Goals each have a workspace for the details: sets and reps, meals, sleep, study sessions, tasks and habits.',
    icon: LayoutGrid,
    targets: ['nav-main', 'bottom-nav'],
  },
  {
    id: 'pulse',
    title: 'Meet Pulse',
    body: 'Pulse is your assistant. Tell it about your day in plain words and it prepares the entries for you to check and save. It can also answer questions about what you logged.',
    icon: Sparkles,
    targets: ['pulse-launcher'],
  },
  {
    id: 'pulse-try',
    title: 'Try it: log breakfast with Pulse',
    body: 'Edit the message or pick another, then press Send. Pulse shows what it would log, and nothing is saved until you press Save on its card.',
    icon: Sparkles,
    kind: 'pulse',
  },
  {
    id: 'history',
    title: 'History and the 7-day lock',
    body: 'Every check-in, workout, meal and session is in History. Days from the last week can still be edited; older days lock, so your record stays honest. Pulse cannot change them either.',
    icon: History,
    route: '/today',
    targets: ['today-history'],
  },
  {
    id: 'achievements',
    title: 'Achievements and XP',
    body: 'Logging earns XP, levels and achievements, from your first check-in to long streaks. See what you have earned and what is next on Achievements.',
    icon: Trophy,
    targets: ['nav-achievements', 'topbar-level'],
  },
  {
    id: 'settings',
    title: 'Settings: connected apps and your data',
    body: 'Connect Claude or ChatGPT, choose your notifications, see what Pulse remembers, export your data or delete your account. On a phone it is under More.',
    icon: Settings,
    targets: ['nav-settings', 'nav-more'],
  },
  {
    id: 'help',
    title: 'Help is always here',
    body: 'Search answers, find example Pulse messages, and replay this tour from Help whenever you want a refresher.',
    icon: CircleHelp,
    targets: ['nav-help', 'nav-more'],
  },
  {
    id: 'done',
    title: 'You are all set',
    body: 'Start with today\'s check-in. Your data stays yours: Neural Log never sells it or shares it with outside parties.',
    icon: PartyPopper,
  },
]
