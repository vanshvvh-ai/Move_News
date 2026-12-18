import { ExternalLink } from 'lucide-react'
import type { FailedExtraction, ScanResponse } from '@/api/models'
import { Badge } from '@/components/ui/badge'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { formatKolkataDateTime } from '@/lib/formatDate'
import { formatCell } from '@/lib/utils'

interface FailedExtractionsModalProps {
  scan: ScanResponse
  open: boolean
  onOpenChange: (open: boolean) => void
}

export function FailedExtractionsModal({
  scan,
  open,
  onOpenChange,
}: FailedExtractionsModalProps) {
  const failures = scan.failed_extractions ?? []
  const failureCount = Math.max(scan.counts.extraction_failed, failures.length)

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="grid-rows-[auto_minmax(0,1fr)] gap-4 overflow-hidden p-4 h-[calc(100dvh-2rem)] max-h-none w-[calc(100vw-2rem)] sm:h-[80vh] sm:max-h-[80vh] sm:max-w-3xl sm:p-6">
        <DialogHeader className="sticky top-0 z-10 border-b border-slate-100 bg-white pb-4 pr-8">
          <DialogTitle>Failed extractions</DialogTitle>
          <DialogDescription>
            {failureCount} failed {failureCount === 1 ? 'extraction' : 'extractions'} for this scan.
          </DialogDescription>
        </DialogHeader>
        <div className="min-h-0 overflow-y-auto" aria-live="polite">
          {failures.length === 0 ? (
            <p className="flex min-h-40 items-center justify-center px-4 text-center text-sm text-slate-600">
              Failure details are not available for this scan.
            </p>
          ) : (
            <ul className="space-y-3 pr-1">
              {failures.map((failure, index) => (
                <FailureItem
                  key={`${failure.url}-${failure.failed_at}-${index}`}
                  failure={failure}
                />
              ))}
            </ul>
          )}
        </div>
      </DialogContent>
    </Dialog>
  )
}

function FailureItem({ failure }: { failure: FailedExtraction }) {
  const headline = formatCell(failure.headline)
  const url = formatCell(failure.url)
  const reason = formatCell(failure.reason)
  const safeUrl = safeHttpUrl(url)
  const displayUrl = url === 'null' ? url : urlLabel(url)

  return (
    <li className="rounded-xl border border-slate-200 bg-white p-4">
      <p className="font-semibold leading-6 text-slate-900">{headline}</p>
      <div className="mt-2 flex flex-wrap items-center gap-2">
        {!safeUrl ? (
          <span className="break-all text-sm text-slate-700">{url}</span>
        ) : (
          <>
            <a
              href={safeUrl}
              target="_blank"
              rel="noopener noreferrer"
              title={url}
              className="max-w-[calc(100%-3rem)] truncate text-sm font-medium text-blue-700 hover:text-blue-800 hover:underline"
            >
              {displayUrl}
            </a>
            <a
              href={safeUrl}
              target="_blank"
              rel="noopener noreferrer"
              title={url}
              aria-label={`Open article: ${headline}`}
              className="inline-flex h-8 w-8 items-center justify-center rounded-md border border-blue-100 text-blue-700 transition-colors hover:bg-blue-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600"
            >
              <ExternalLink className="h-4 w-4" aria-hidden="true" />
            </a>
          </>
        )}
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <Badge>{reason}</Badge>
        <time
          dateTime={formatCell(failure.failed_at)}
          className="text-xs text-slate-500"
        >
          {formatKolkataDateTime(failure.failed_at)}
        </time>
      </div>
    </li>
  )
}

function urlLabel(value: string): string {
  try {
    const hostname = new URL(value).hostname
    return hostname || value.slice(0, 64)
  } catch {
    return value.length > 64 ? `${value.slice(0, 61)}…` : value
  }
}

function safeHttpUrl(value: string): string | null {
  try {
    const url = new URL(value)
    return url.protocol === 'http:' || url.protocol === 'https:' ? url.href : null
  } catch {
    return null
  }
}
