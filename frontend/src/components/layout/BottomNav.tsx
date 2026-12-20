import { useEffect, useState } from 'react'
import { NavLink } from 'react-router'
import { LogOut, Menu } from 'lucide-react'

import { cn } from '../../lib/cn'
import { useCurrentUser } from '../../api/queries'
import { ADMIN_SECTION, accentText, HELP_SECTION, OVERFLOW_SECTIONS, PRIMARY_SECTIONS, SETTINGS_SECTION } from '../../navigation'
import { Modal } from '../ui/Modal'
import { UserAvatar } from '../ui/UserAvatar'
import { api } from '../../api/client'
import { Button } from '../ui/Button'
import { onTidyScreen } from '../tour/tourBus'

const TAB_CLASSES =
  'flex flex-1 flex-col items-center justify-center gap-1 py-2 text-caption transition-colors duration-200 ease-apple active:scale-95'

/**
 * Mobile navigation. Deliberately a thumb-reachable tab bar rather than a
 * shrunken sidebar - logging has to be fast from a phone (brief §42).
 */
export function BottomNav() {
  const [moreOpen, setMoreOpen] = useState(false)
  const user = useCurrentUser()
  const [signingOut, setSigningOut] = useState(false)
  const [signOutError, setSignOutError] = useState('')
  // The walkthrough closes the sheet before each step.
  useEffect(() => onTidyScreen(() => setMoreOpen(false)), [])

  async function signOut() {
    setSigningOut(true)
    setSignOutError('')
    try {
      await api.post('/logout')
      window.location.href = '/login'
    } catch {
      setSignOutError('Could not sign out. Please try again.')
      setSigningOut(false)
    }
  }

  return (
    <>
      {/* The same frosted material as the sidebar and the top bar, and the
          safe-area inset so the tabs clear a phone's home indicator rather than
          sitting underneath it. */}
      <nav
        aria-label="Main"
        data-tour="bottom-nav"
        className="material-chrome fixed inset-x-0 bottom-0 z-30 flex border-t border-line pb-[env(safe-area-inset-bottom,0px)] lg:hidden"
      >
        {PRIMARY_SECTIONS.map((section) => {
          const Icon = section.icon
          return (
            <NavLink
              key={section.path}
              to={section.path}
              end={section.path === '/'}
              className={({ isActive }) =>
                cn(TAB_CLASSES, isActive ? 'text-ink' : 'text-ink-subtle')
              }
            >
              {({ isActive }) => (
                <>
                  <Icon
                    size={20}
                    className={isActive ? accentText[section.accent] : undefined}
                    aria-hidden
                  />
                  <span>{section.label}</span>
                </>
              )}
            </NavLink>
          )
        })}

        <button
          type="button"
          onClick={() => setMoreOpen(true)}
          data-tour="nav-more"
          className={cn(TAB_CLASSES, 'text-ink-subtle')}
        >
          <Menu size={20} aria-hidden />
          <span>More</span>
        </button>
      </nav>

      <Modal open={moreOpen} onClose={() => setMoreOpen(false)} title="All sections" size="sm">
        <ul className="grid grid-cols-2 gap-2">
          {[...OVERFLOW_SECTIONS, SETTINGS_SECTION, HELP_SECTION, ...(user.data?.is_admin ? [ADMIN_SECTION] : [])].map((section) => {
            const Icon = section.icon
            return (
              <li key={section.path}>
                <NavLink
                  to={section.path}
                  aria-label={section.path === '/profile' && user.data?.username ? `${user.data.username}'s profile` : section.label}
                  onClick={() => setMoreOpen(false)}
                  className="flex items-center gap-2.5 rounded-md border border-line px-3 py-2.5 text-label text-ink-muted transition-colors duration-200 ease-apple hover:bg-surface-raised hover:text-ink"
                >
                  {section.path === '/profile' && user.data?.username ? <UserAvatar username={user.data.username} className="sidebar-avatar" /> : <Icon size={17} className={accentText[section.accent]} aria-hidden />}
                  <span className="min-w-0 truncate">{section.path === '/profile' ? user.data?.username || section.label : section.label}</span>
                </NavLink>
              </li>
            )
          })}
        </ul>
        <div className="mt-4 border-t border-line pt-4">
          <Button className="w-full" icon={LogOut} onClick={() => void signOut()} loading={signingOut}>Sign out</Button>
          {signOutError && <p role="alert" className="mt-2 text-meta text-danger">{signOutError}</p>}
        </div>
      </Modal>
    </>
  )
}
