import { useState } from 'react'
import { ArrowLeft, ArrowRight, Check } from 'lucide-react'

import { Button } from '../ui/Button'
import { Modal } from '../ui/Modal'
import { cn } from '../../lib/cn'
import { AppMark } from './AppMark'
import { ConnectorAddress } from './ConnectorAddress'
import type { AppGuide } from './connectGuides'

interface ConnectAppGuideProps {
  guide: AppGuide
  url: string
  onClose: () => void
}

/**
 * Step-by-step setup for one app, as a modal named "Connect <app>".
 *
 * Every step stays listed, so you can see how long it is and jump back to the
 * address; only the current one is open. Mounted only while shown, so it
 * always starts at step one.
 */
export function ConnectAppGuide({ guide, url, onClose }: ConnectAppGuideProps) {
  const [step, setStep] = useState(0)
  const last = guide.steps.length - 1

  return (
    <Modal
      open
      onClose={onClose}
      title={`Connect ${guide.app}`}
      description={guide.availability}
      footer={
        <>
          <span className="mr-auto self-center tabular text-meta text-ink-muted" aria-live="polite">
            Step {step + 1} of {guide.steps.length}
          </span>
          <Button size="sm" variant="ghost" icon={ArrowLeft} disabled={step === 0} onClick={() => setStep(step - 1)}>
            Back
          </Button>
          {step < last ? (
            <Button size="sm" variant="primary" icon={ArrowRight} iconPosition="end" onClick={() => setStep(step + 1)}>
              Next
            </Button>
          ) : (
            <Button size="sm" variant="primary" icon={Check} onClick={onClose}>
              Done
            </Button>
          )}
        </>
      }
    >
      <div className="mb-4 flex items-center gap-3">
        <AppMark app={guide.app} />
        <div
          className="flex flex-1 gap-1"
          role="progressbar"
          aria-label="Setup progress"
          aria-valuemin={1}
          aria-valuemax={guide.steps.length}
          aria-valuenow={step + 1}
        >
          {guide.steps.map((item, index) => (
            <span
              key={item.title}
              className={cn(
                'h-1 flex-1 rounded-full transition-colors duration-200',
                index <= step ? 'bg-brand' : 'bg-surface-raised',
              )}
            />
          ))}
        </div>
      </div>

      <ol className="flex flex-col" aria-label={`Steps to connect ${guide.app}`}>
        {guide.steps.map((item, index) => {
          const current = index === step
          const done = index < step
          return (
            <li key={item.title} className="relative flex gap-3 pb-4 last:pb-0" aria-current={current ? 'step' : undefined}>
              {/* The rail joining one step's number to the next. */}
              {index < last && (
                <span className="absolute bottom-0 left-[13px] top-8 w-px bg-line" aria-hidden />
              )}
              <button
                type="button"
                onClick={() => setStep(index)}
                aria-label={`Step ${index + 1}: ${item.title}`}
                className={cn(
                  'grid size-7 shrink-0 place-items-center rounded-full border text-meta font-semibold tabular transition-colors',
                  current
                    ? 'border-brand bg-brand text-white'
                    : done
                      ? 'border-brand/40 bg-brand/12 text-brand'
                      : 'border-line bg-surface-base text-ink-muted hover:text-ink',
                )}
              >
                {done ? <Check size={14} aria-hidden /> : index + 1}
              </button>
              <div className="min-w-0 flex-1 pt-1">
                <button
                  type="button"
                  onClick={() => setStep(index)}
                  className={cn(
                    'text-left text-label transition-colors',
                    current ? 'font-semibold text-ink' : 'text-ink-muted hover:text-ink',
                  )}
                  tabIndex={-1}
                >
                  {item.title}
                </button>
                {current && (
                  <div className="mt-1.5 flex flex-col gap-3">
                    <p className="text-label text-ink-muted">{item.body}</p>
                    {item.address && <ConnectorAddress url={url} testId="guide-mcp-url" />}
                    {item.examples && (
                      <ul className="flex flex-col gap-1.5" aria-label="Prompts to try">
                        {item.examples.map((example) => (
                          <li
                            key={example}
                            className="rounded-md border border-line bg-surface-base px-3 py-2 text-label text-ink"
                          >
                            “{example}”
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                )}
              </div>
            </li>
          )
        })}
      </ol>
    </Modal>
  )
}
