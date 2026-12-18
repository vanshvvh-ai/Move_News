import { useState } from 'react'
import { Activity, CalendarDays, Info } from 'lucide-react'
import { Header } from '@/components/layout/Header'
import { PageContainer } from '@/components/layout/PageContainer'
import { DateFilter } from '@/components/movements/DatePicker/DateFilter'
import { HistoryModal } from '@/components/movements/HistoryModal'
import { MovementSummaryModal } from '@/components/movements/MovementSummaryModal'
import { MovementsTable } from '@/components/movements/MovementsTable'
import { ExtractChoiceDialog } from '@/components/scan/ExtractChoiceDialog'
import { FailedExtractionsModal } from '@/components/scan/FailedExtractionsModal'
import { RegionSelectDialog } from '@/components/scan/RegionSelectDialog'
import { ScanStatusCard } from '@/components/scan/ScanStatusCard'
import { StopScanDialog } from '@/components/scan/StopScanDialog'
import { Badge } from '@/components/ui/badge'
import { useMovements } from '@/hooks/useMovements'
import { useScan } from '@/hooks/useScan'
import { useStopScan } from '@/hooks/useStopScan'
import { todayInKolkata } from '@/lib/formatDate'

export function Dashboard() {
  const [selectedDate, setSelectedDate] = useState(todayInKolkata)
  const [historyOpen, setHistoryOpen] = useState(false)
  const [summaryId, setSummaryId] = useState<number | null>(null)
  const [summaryOpen, setSummaryOpen] = useState(false)
  const [dismissedScanId, setDismissedScanId] = useState<string | null>(null)
  const [regionDialogOpen, setRegionDialogOpen] = useState(false)
  const [stopDialogOpen, setStopDialogOpen] = useState(false)
  const [failuresOpen, setFailuresOpen] = useState(false)
  const scanState = useScan()
  const stopMutation = useStopScan({
    onNotFound: (scanId) => scanState.clearScan(scanId),
  })
  const movementsQuery = useMovements(selectedDate)
  const extractDialogOpen =
    scanState.scan?.status === 'fetched' &&
    dismissedScanId !== scanState.scan.scan_id

  function openSummary(id: number) {
    setSummaryId(id)
    setSummaryOpen(true)
  }

  return (
    <div className="min-h-screen bg-slate-50/70">
      <Header
        scanDisabled={scanState.isRunning || scanState.isStarting}
        scanning={scanState.isStarting}
        onScan={() => setRegionDialogOpen(true)}
        onOpenHistory={() => setHistoryOpen(true)}
      />
      <PageContainer className="space-y-7">
        <section className="relative overflow-hidden rounded-3xl border border-blue-100 bg-white px-6 py-7 shadow-sm sm:px-9 sm:py-9">
          <div className="absolute -right-12 -top-20 h-56 w-56 rounded-full bg-blue-50" aria-hidden="true" />
          <div className="relative max-w-3xl">
            <Badge className="gap-1.5">
              <Activity className="h-3.5 w-3.5" aria-hidden="true" />
              Aviation leadership intelligence
            </Badge>
            <h1 className="mt-4 text-3xl font-bold tracking-tight text-slate-950 sm:text-4xl">
              Track the people moving aviation forward.
            </h1>
            <p className="mt-3 max-w-2xl text-sm leading-6 text-slate-600 sm:text-base">
              Scan current headlines, review leadership changes, and explore the movements your team
              has discovered.
            </p>
            <div className="mt-5 flex items-center gap-2 text-sm text-slate-500">
              <CalendarDays className="h-4 w-4 text-blue-700" aria-hidden="true" />
              Dates and scan times are shown in Asia/Kolkata.
            </div>
          </div>
        </section>

        {scanState.latestError && !scanState.scan && !scanState.isLatestLoading && (
          <div className="flex items-start gap-3 rounded-xl border border-blue-100 bg-blue-50 px-4 py-3 text-sm text-slate-700" role="alert">
            <Info className="mt-0.5 h-4 w-4 shrink-0 text-blue-700" aria-hidden="true" />
            <p>Could not check the latest scan: {scanState.latestError.message}</p>
          </div>
        )}

        {(scanState.scan || scanState.isLatestLoading || scanState.scanError) && (
          <ScanStatusCard
            scan={scanState.scan}
            loading={scanState.isLatestLoading || scanState.isScanLoading}
            error={scanState.scanError}
            onRetry={() => setRegionDialogOpen(true)}
            onChooseExtraction={() => setDismissedScanId(null)}
            onStopScan={() => {
              if (scanState.scanId) setDismissedScanId(scanState.scanId)
              setStopDialogOpen(true)
            }}
            onViewFailures={() => setFailuresOpen(true)}
          />
        )}

        <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
          <div className="flex flex-col gap-4 border-b border-slate-100 p-5 sm:flex-row sm:items-center sm:justify-between sm:px-6">
            <div>
              <h2 className="text-lg font-semibold text-slate-900">Movements</h2>
              <p className="mt-1 text-sm text-slate-500">
                Leadership changes discovered on the selected day.
              </p>
            </div>
            <DateFilter value={selectedDate} onChange={setSelectedDate} />
          </div>
          <div className="overflow-x-auto">
            <MovementsTable
              data={movementsQuery.data}
              loading={movementsQuery.isLoading}
              error={movementsQuery.error}
              onRetry={() => void movementsQuery.refetch()}
              onViewSummary={openSummary}
              emptyTitle="No movements for this date"
              emptyDescription="Choose another date or scan headlines to find new aviation leadership changes."
            />
          </div>
          {movementsQuery.isFetching && !movementsQuery.isLoading && (
            <p className="sr-only" aria-live="polite">Refreshing movements.</p>
          )}
        </section>
      </PageContainer>

      <ExtractChoiceDialog
        open={extractDialogOpen}
        onOpenChange={(open) => {
          if (open) setDismissedScanId(null)
          else if (scanState.scanId) setDismissedScanId(scanState.scanId)
        }}
        loading={scanState.isExtracting}
        onExtractMovements={() => {
          if (scanState.scanId) setDismissedScanId(scanState.scanId)
          scanState.extractMovements()
        }}
      />
      <RegionSelectDialog
        open={regionDialogOpen}
        onOpenChange={setRegionDialogOpen}
        onStartScan={scanState.startScan}
        starting={scanState.isStarting}
      />
      <StopScanDialog
        open={stopDialogOpen}
        onOpenChange={setStopDialogOpen}
        stopping={stopMutation.isPending}
        onConfirm={() => {
          if (scanState.scanId) {
            stopMutation.mutate(scanState.scanId, {
              onSuccess: () => setStopDialogOpen(false),
            })
          }
        }}
      />
      {scanState.scan && (
        <FailedExtractionsModal
          scan={scanState.scan}
          open={failuresOpen}
          onOpenChange={setFailuresOpen}
        />
      )}
      <HistoryModal
        open={historyOpen}
        onOpenChange={setHistoryOpen}
        onViewSummary={openSummary}
      />
      <MovementSummaryModal
        movementId={summaryId}
        open={summaryOpen}
        onOpenChange={setSummaryOpen}
      />
    </div>
  )
}
