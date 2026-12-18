import { useDeferredValue, useState } from 'react'
import { Building2, Search } from 'lucide-react'
import { useHistory } from '@/hooks/useHistory'
import { Input } from '@/components/ui/input'
import { Pagination } from '@/components/ui/pagination'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { MovementsTable } from './MovementsTable'

interface HistoryModalProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  onViewSummary: (id: number) => void
}

const PAGE_SIZE = 25

export function HistoryModal({ open, onOpenChange, onViewSummary }: HistoryModalProps) {
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [company, setCompany] = useState('')
  const [search, setSearch] = useState('')
  const [page, setPage] = useState(1)
  const deferredSearch = useDeferredValue(search.trim())
  const historyQuery = useHistory(
    {
      from: from || undefined,
      to: to || undefined,
      page,
      page_size: PAGE_SIZE,
      company: company.trim() || undefined,
      q: deferredSearch || undefined,
    },
    open,
  )

  function updateFilter(update: () => void) {
    update()
    setPage(1)
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="grid-rows-[auto_auto_minmax(0,1fr)_auto] gap-4 overflow-hidden p-3 h-[calc(100dvh-1rem)] max-h-none w-[calc(100vw-1rem)] max-w-none sm:h-[85vh] sm:max-h-[85vh] sm:w-[90vw] sm:max-w-6xl sm:gap-5 sm:p-6">
        <DialogHeader className="pr-8">
          <DialogTitle>Movement history</DialogTitle>
          <DialogDescription>
            Search previously discovered leadership changes. Results are ordered newest first.
          </DialogDescription>
        </DialogHeader>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <label className="space-y-1.5 text-xs font-medium text-slate-600">
            From
            <Input
              type="date"
              value={from}
              onChange={(event) => updateFilter(() => setFrom(event.target.value))}
            />
          </label>
          <label className="space-y-1.5 text-xs font-medium text-slate-600">
            To
            <Input
              type="date"
              value={to}
              onChange={(event) => updateFilter(() => setTo(event.target.value))}
            />
          </label>
          <label className="relative space-y-1.5 text-xs font-medium text-slate-600">
            <span className="block">Company</span>
            <Building2 className="pointer-events-none absolute bottom-3 left-3 h-4 w-4 text-slate-400" aria-hidden="true" />
            <Input
              className="pl-9"
              value={company}
              maxLength={200}
              placeholder="Filter by company"
              onChange={(event) => updateFilter(() => setCompany(event.target.value))}
            />
          </label>
          <label className="relative space-y-1.5 text-xs font-medium text-slate-600">
            <span className="block">Search</span>
            <Search className="pointer-events-none absolute bottom-3 left-3 h-4 w-4 text-slate-400" aria-hidden="true" />
            <Input
              className="pl-9"
              value={search}
              maxLength={200}
              placeholder="Executive, role, company"
              onChange={(event) => updateFilter(() => setSearch(event.target.value))}
            />
          </label>
        </div>
        <div className="min-h-0 overflow-auto rounded-xl border border-slate-200">
          <MovementsTable
            data={historyQuery.data?.items}
            loading={historyQuery.isLoading || historyQuery.isFetching}
            error={historyQuery.error}
            onRetry={() => void historyQuery.refetch()}
            onViewSummary={onViewSummary}
            emptyTitle="No history matches"
            emptyDescription="Try a wider date range or adjust your filters."
          />
        </div>
        <div className="flex flex-col gap-3 border-t border-slate-100 pt-3 sm:flex-row sm:items-center sm:justify-between">
          <p className="text-sm text-slate-500" aria-live="polite">
            {historyQuery.data ? `${historyQuery.data.total} movement(s)` : 'Loading history…'}
          </p>
          <Pagination
            page={historyQuery.data?.page ?? page}
            totalPages={historyQuery.data?.total_pages ?? 0}
            onPageChange={setPage}
          />
        </div>
      </DialogContent>
    </Dialog>
  )
}
