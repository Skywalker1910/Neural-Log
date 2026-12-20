import { ClaudeIcon, OpenAIIcon } from './BrandIcons'
import type { SupportedApp } from './connectGuides'

/** An app's brand mark on a small raised tile. */
export function AppMark({ app, size = 'md' }: { app: SupportedApp; size?: 'md' | 'lg' }) {
  const Icon = app === 'Claude' ? ClaudeIcon : OpenAIIcon
  return (
    <span
      className={
        size === 'lg'
          ? 'grid size-11 shrink-0 place-items-center rounded-md border border-line bg-surface-raised text-ink'
          : 'grid size-9 shrink-0 place-items-center rounded-md border border-line bg-surface-raised text-ink'
      }
    >
      <Icon size={size === 'lg' ? 24 : 20} />
    </span>
  )
}
