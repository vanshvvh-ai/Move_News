import {
  AlertCircle,
  Check,
  ChevronRight,
  Clock3,
  LoaderCircle,
  RotateCw,
  Sparkles,
} from 'lucide-react'
import type { ScanResponse, ScanStatus } from '@/api/models'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { formatKolkataDateTime } from '@/lib/formatDate'

interface ScanStatusCardProps {
  scan?: ScanResponse
  loading: boolean
  error?: Error | null
  onRetry: () => void
  onChooseExtraction: () => void
  onStopScan: () => void
  onViewFailures: () => void
}

const COUNT_ITEMS = [
  ['headlines_found', 'Headlines found'],
  ['leadership_candidates', 'Leadership candidates'],
  ['extraction_attempted', 'Extraction attempted'],
  ['movements_saved', 'Movements saved'],
  ['extraction_failed', 'Extraction failed'],
  ['skipped_old_articles', 'Skipped old articles'],
] as const

function statusIcon(status: ScanStatus) {
  if (status === 'done') return <Check className="h-4 w-4" aria-hidden="true" />
  if (status === 'cancelled') return <Check className="h-4 w-4" aria-hidden="true" />
  if (status === 'failed') return <AlertCircle className="h-4 w-4" aria-hidden="true" />
  if (status === 'fetched') return <Sparkles className="h-4 w-4" aria-hidden="true" />
  return <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
}

function statusLabel(status: ScanStatus): string {
  if (status === 'stopping') return 'Stopping…'
  if (status === 'cancelled') return 'Cancelled'
  return status.charAt(0).toUpperCase() + status.slice(1)
}

export function ScanStatusCard({
  scan,
  loading,
  error,
  onRetry,
  onChooseExtraction,
  onStopScan,
  onViewFailures,
}: ScanStatusCardProps) {
  if (loading) {
    return (
      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm" aria-label="Loading scan status">
        <Skeleton className="h-5 w-44" />
        <Skeleton className="mt-4 h-4 w-3/4" />
      </section>
    )
  }
  if (error) {
    return (
      <section className="rounded-2xl border border-blue-100 bg-blue-50/60 p-5" role="alert">
        <h2 className="font-semibold text-slate-900">Scan status unavailable</h2>
        <p className="mt-1 text-sm text-slate-600">{error.message}</p>
        <Button className="mt-4" variant="secondary" size="sm" onClick={onRetry}>
          <RotateCw className="h-4 w-4" aria-hidden="true" />
          Retry scan
        </Button>
      </section>
    )
  }
  if (!scan) return null

  const active = ['queued', 'fetching', 'extracting', 'stopping'].includes(scan.status)
  const stoppable = ['queued', 'fetching', 'extracting', 'fetched'].includes(scan.status)
  const failedCount = Math.max(
    scan.counts.extraction_failed,
    scan.failed_extractions?.length ?? 0,
  )
  const failuresAvailable =
    scan.counts.extraction_failed > 0 || (scan.failed_extractions?.length ?? 0) > 0
  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6" aria-live="polite">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-base font-semibold text-slate-900">Scan status</h2>
            <Badge className="gap-1.5 capitalize">
              {statusIcon(scan.status)}
              {statusLabel(scan.status)}
            </Badge>
            <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-medium capitalize text-slate-600">
              {scan.phase === 'stopping' ? 'Stopping…' : scan.phase}
            </span>
          </div>
          <p className="mt-2 text-sm text-slate-600">
            {scan.status === 'cancelled' ? 'Scan cancelled.' : scan.progress_message}
          </p>
          <p className="mt-1 flex items-center gap-1.5 text-xs text-slate-500">
            <Clock3 className="h-3.5 w-3.5" aria-hidden="true" />
            Started {formatKolkataDateTime(scan.started_at)}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
        {scan.status === 'fetched' && (
          <Button variant="secondary" onClick={onChooseExtraction}>
            <Sparkles className="h-4 w-4" aria-hidden="true" />
            Choose extraction
          </Button>
        )}
        {scan.status === 'failed' && (
          <Button onClick={onRetry}>
            <RotateCw className="h-4 w-4" aria-hidden="true" />
            Scan again
          </Button>
        )}
        {stoppable && (
          <Button variant="outline" onClick={onStopScan}>
            Stop scan
          </Button>
        )}
        {scan.status === 'stopping' && (
          <Button variant="outline" disabled>
            <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
            Stopping…
          </Button>
        )}
        </div>
      </div>
      {scan.error && (
        <p className="mt-4 rounded-lg border border-blue-100 bg-blue-50 px-3 py-2 text-sm font-medium text-blue-900" role="alert">
          {scan.error}
        </p>
      )}
      <dl className="mt-5 grid grid-cols-2 gap-3 border-t border-slate-100 pt-4 sm:grid-cols-3 lg:grid-cols-6">
        {COUNT_ITEMS.map(([key, label]) => (
          <div
            key={key}
            className={
              key === 'extraction_failed' && failuresAvailable
                ? 'rounded-xl'
                : undefined
            }
          >
          {key === 'extraction_failed' && failuresAvailable ? (
          <button
            type="button"
            onClick={onViewFailures}
            aria-label={`View ${failedCount} failed extractions`}
            className="group w-full cursor-pointer rounded-xl bg-slate-50 p-3 text-left transition-colors hover:bg-blue-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600"
          >
            <dt className="text-xs text-slate-500">{label}</dt>
            <dd className="mt-1 flex items-center justify-between text-xl font-semibold tabular-nums text-slate-900">
              {scan.counts[key]}
              <span className="flex items-center gap-1 text-xs font-medium text-blue-700">
                View
                <ChevronRight className="h-4 w-4" aria-hidden="true" />
              </span>
            </dd>
          </button>
          ) : (
          <div className="rounded-xl bg-slate-50 p-3">
            <dt className="text-xs text-slate-500">{label}</dt>
            <dd className="mt-1 text-xl font-semibold tabular-nums text-slate-900">
              {scan.counts[key]}
            </dd>
          </div>
          )}
          </div>
        ))}
      </dl>
      {active && <p className="sr-only">Scan is in progress. This status refreshes automatically.</p>}
    </section>
  )
}
