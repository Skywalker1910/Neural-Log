import {
  CalendarCheck,
  CircleHelp,
  Globe,
  History,
  House,
  LayoutGrid,
  PartyPopper,
  Settings,
  Sparkles,
  Trophy,
  type LucideIcon,
} from 'lucide-react'

import type { PracticeSignal } from '../../lib/practiceBus'

/**
 * The walkthrough, one entry per step.
 *
 * `targets` are `data-tour` ids on real elements, tried in order: the first one
 * that is actually visible gets the spotlight. That is how one step works on
 * both layouts - the sidebar is display:none on a phone, so a step aimed at
 * `nav-settings` falls through to `nav-more`, the bottom bar's More button. If
 * none is visible (Pulse switched off, say), the card shows centred instead.
 *
 * `route` navigates first, for a step whose element lives on another page. A
 * route may open something (`/settings?zone=account`); leaving the step closes
 * it again, because the tour tidies the screen before every step.
 *
 * Step ids are stored server-side as `last_step`, so keep them short slugs.
 */
export interface TourStep {
  id: string
  title: string
  /** For a practice step: what to do. */
  body: string
  icon: LucideIcon
  targets?: string[]
  route?: string
  /** The Pulse step, which renders a composer before it waits. */
  kind?: 'pulse'
  /**
   * A practice step. The page stays usable (a ring, not a dimmed shield), and
   * the step waits for the app itself to report that the thing was done - a
   * success handler (lib/practiceBus.ts) or the address changing - never for a
   * button on the tour card. Skip step is always there.
   */
  practice?: Practice
}

export interface Practice {
  /** What finishes it: a success handler's signal, or arriving at a page. */
  until: { signal: PracticeSignal } | { path: string }
  /** The Pulse step only: what to do once Pulse is open with the message. */
  waiting?: string
  /** Shown once it is done. */
  doneTitle: string
  doneBody: string
  /** How to take it back. Always said, because practice uses the real log. */
  undo: string
  /** Saved as a tutorial event when it is done. */
  records?: 'pulse_complete'
}

export const PULSE_SAMPLES = [
  'I had oats and a coffee for breakfast',
  'I drank 500 ml of water',
  'Read for 30 minutes before bed',
]

export const TOUR_STEPS: TourStep[] = [
  {
    id: 'welcome',
    title: 'Welcome to Neural Log',
    body: 'A few minutes on the parts you will use every day, with some to try for real. Anything you try here is saved to your real log; every step shows how to undo it. Skip a step, or the whole tour, whenever you like. Escape closes it.',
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
    title: 'Try it: check in for today',
    body: 'Answer a card or two (swipe or tap to skip the rest), then press Save day on the last card. It takes a minute and keeps your streak alive.',
    icon: CalendarCheck,
    route: '/today',
    targets: ['today-checkin'],
    practice: {
      until: { signal: 'day-saved' },
      doneTitle: 'Nice, that\'s logged',
      doneBody: 'Today is saved: your streak, Home and your attributes have counted it.',
      undo: 'To change it, edit any answer on Today and press Update day. Days stay editable for a week.',
    },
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
    title: 'Try it: log something with Pulse',
    body: 'Pick a message or write your own, then press Open in Pulse. It is typed in for you, and nothing is sent until you press Send in Pulse.',
    icon: Sparkles,
    kind: 'pulse',
    targets: ['pulse-launcher'],
    practice: {
      until: { signal: 'pulse-applied' },
      waiting: 'Press Send in Pulse. It logs what you said, or asks a question first if it needs one; anything it would delete waits for you to press Save.',
      doneTitle: 'Nice, that\'s logged',
      doneBody: 'Pulse saved it to your log and lists what it changed, with a link to where it landed.',
      undo: 'Changed your mind? Press Undo next to the entry in Pulse and it is removed.',
      records: 'pulse_complete',
    },
  },
  {
    id: 'history',
    title: 'Try it: open your History',
    body: 'Every check-in, workout, meal and session is in History. Press History to open the list.',
    icon: History,
    route: '/today',
    targets: ['today-history'],
    practice: {
      until: { path: '/history' },
      doneTitle: 'This is everything you logged',
      doneBody: 'Days from the last week can still be edited; older days lock, so your record stays honest. Pulse cannot change them either.',
      undo: 'Nothing changed: you only looked.',
    },
  },
  {
    id: 'achievements',
    title: 'Try it: see your achievements',
    body: 'Logging earns XP, levels and badges, from your first check-in to long streaks. Open Achievements to see what you have earned and what is next.',
    icon: Trophy,
    targets: ['nav-achievements', 'topbar-level'],
    practice: {
      until: { path: '/achievements' },
      doneTitle: 'Your badges live here',
      doneBody: 'What you just did may already have earned one. Finishing this tour earns another.',
      undo: 'Nothing changed: you only looked.',
    },
  },
  {
    id: 'timezone',
    title: 'Try it: check your time zone',
    body: 'Your days, the Sunday letter and Pulse notes follow this clock. Pick yours, then press Save and close. Already right? Press Done.',
    icon: Globe,
    route: '/settings?zone=account',
    targets: ['settings-time-zone'],
    practice: {
      until: { signal: 'settings-saved:account' },
      doneTitle: 'Your clock is set',
      doneBody: 'Today starts and ends at midnight where you are.',
      undo: 'Moved, or picked the wrong one? Change it any time in Settings, Account and security.',
    },
  },
  {
    id: 'settings',
    title: 'Settings: connected apps and your data',
    body: 'Each tile opens one area. Connect Claude or ChatGPT in Apps and integrations; download everything or delete your account in Your data. On a phone, Settings is under More.',
    icon: Settings,
    route: '/settings',
    targets: ['settings-apps'],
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
    body: 'Check in every day, and tell Pulse whatever is quicker to say than to type. Your data stays yours: Neural Log never sells it or shares it with outside parties.',
    icon: PartyPopper,
  },
]
