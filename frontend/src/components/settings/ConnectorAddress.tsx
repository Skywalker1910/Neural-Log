import { useEffect, useState } from 'react'
import { Check, Copy } from 'lucide-react'

import { Button } from '../ui/Button'

/** The MCP address to paste into Claude or ChatGPT, with a Copy button. */
export function ConnectorAddress({ url, testId }: { url: string; testId?: string }) {
  const [copied, setCopied] = useState(false)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    if (!copied) return
    const timer = window.setTimeout(() => setCopied(false), 1500)
    return () => window.clearTimeout(timer)
  }, [copied])

  const copy = () => {
    setFailed(false)
    // The clipboard is refused on plain http and in some embedded browsers;
    // say so rather than pretend, and the address is still there to select.
    if (!navigator.clipboard) {
      setFailed(true)
      return
    }
    navigator.clipboard.writeText(url).then(() => setCopied(true), () => setFailed(true))
  }

  return (
    <div>
      <div className="flex items-center gap-2">
        <code
          className="min-w-0 flex-1 truncate rounded-md border border-line bg-surface-base px-3 py-2 text-label text-ink select-all"
          data-testid={testId}
          title={url}
        >
          {url}
        </code>
        <Button size="sm" icon={copied ? Check : Copy} onClick={copy} aria-label="Copy the connector address">
          {copied ? 'Copied' : 'Copy'}
        </Button>
      </div>
      {failed && (
        <p className="mt-1.5 text-meta text-warning">
          Could not copy here. Select the address and copy it yourself.
        </p>
      )}
    </div>
  )
}
