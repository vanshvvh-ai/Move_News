import { ExternalLink, FileText } from 'lucide-react'
import { ApiError } from '@/api/client'
import { useMovementSummary } from '@/hooks/useMovementSummary'
import { formatCell } from '@/lib/utils'
import { Badge } from '@/components/ui/badge'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Skeleton } from '@/components/ui/skeleton'

interface MovementSummaryModalProps {
  movementId: number | null
  open: boolean
  onOpenChange: (open: boolean) => void
}

export function MovementSummaryModal({
  movementId,
  open,
  onOpenChange,
}: MovementSummaryModalProps) {
  const summaryQuery = useMovementSummary(movementId, open)
  const error = summaryQuery.error
  const isMissing = error instanceof ApiError && error.status === 404

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-2xl">
        <DialogHeader>
          <span className="mb-1 flex h-10 w-10 items-center justify-center rounded-xl bg-blue-50 text-blue-700">
            <FileText className="h-5 w-5" aria-hidden="true" />
          </span>
          <DialogTitle>Movement summary</DialogTitle>
          <DialogDescription>Details and source links for this leadership change.</DialogDescription>
        </DialogHeader>
        {summaryQuery.isLoading ? (
          <div className="space-y-3 py-2" aria-label="Loading movement summary">
            <Skeleton className="h-5 w-52" />
            <Skeleton className="h-4 w-36" />
            <Skeleton className="h-24 w-full" />
          </div>
        ) : error ? (
          <div className="rounded-xl border border-blue-100 bg-blue-50 p-4" role="alert">
            <p className="font-semibold text-slate-900">
              {isMissing ? 'Movement not found' : 'Could not load summary'}
            </p>
            <p className="mt-1 text-sm text-slate-700">{error.message}</p>
          </div>
        ) : summaryQuery.data ? (
          <div className="space-y-5">
            <div>
              <p className="text-lg font-semibold text-slate-900">
                {formatCell(summaryQuery.data.executive_name)}
              </p>
              <Badge className="mt-2">{formatCell(summaryQuery.data.company)}</Badge>
            </div>
            <section aria-labelledby="movement-summary-heading">
              <h3 id="movement-summary-heading" className="text-sm font-semibold text-slate-700">
                Summary
              </h3>
              <p className="mt-2 whitespace-pre-wrap leading-7 text-slate-700">
                {formatCell(summaryQuery.data.summary)}
              </p>
            </section>
            <section aria-labelledby="movement-sources-heading">
              <h3 id="movement-sources-heading" className="text-sm font-semibold text-slate-700">
                Sources
              </h3>
              <ul className="mt-2 space-y-2">
                <li>
                  <SourceLink
                    url={summaryQuery.data.source_url}
                    title="Primary source"
                  />
                </li>
                {summaryQuery.data.sources.map((source) => (
                  <li key={`${source.source_url}-${source.source_name ?? ''}`}>
                    <SourceLink
                      url={source.source_url}
                      title={source.source_name ?? source.source_url}
                    />
                  </li>
                ))}
              </ul>
            </section>
          </div>
        ) : null}
      </DialogContent>
    </Dialog>
  )
}

function SourceLink({
  url,
  title,
}: {
  url: string | null | undefined
  title: string | null | undefined
}) {
  const formattedUrl = formatCell(url)
  const formattedTitle = formatCell(title)
  if (formattedUrl === 'null') {
    return (
      <div className="text-sm text-slate-700">
        <p>{formattedTitle}</p>
        <p>{formattedUrl}</p>
      </div>
    )
  }
  return (
    <div className="space-y-0.5">
      <a
        href={formattedUrl}
        target="_blank"
        rel="noreferrer"
        className="inline-flex max-w-full items-center gap-2 break-all text-sm font-medium text-blue-700 hover:text-blue-800 hover:underline"
      >
        <span className="truncate">{formattedTitle}</span>
        <ExternalLink className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      </a>
      <p className="break-all text-xs text-slate-500">{formattedUrl}</p>
    </div>
  )
}
