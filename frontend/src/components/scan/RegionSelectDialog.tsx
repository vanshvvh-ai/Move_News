import { useEffect, useMemo, useRef, useState } from 'react'
import { LoaderCircle, RotateCw } from 'lucide-react'
import { toast } from 'sonner'
import { ApiError } from '@/api/client'
import type { Region } from '@/api/models'
import { useRegions } from '@/hooks/useRegions'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'

interface RegionSelectDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  onStartScan: (regions: string[]) => Promise<void>
  starting: boolean
}

export function RegionSelectDialog({
  open,
  onOpenChange,
  onStartScan,
  starting,
}: RegionSelectDialogProps) {
  const regionsQuery = useRegions(open)
  const [chosenCodes, setChosenCodes] = useState<string[] | null>(null)
  const [submitError, setSubmitError] = useState<string | null>(null)
  const selectAllRef = useRef<HTMLInputElement>(null)
  const regions = regionsQuery.data ?? []
  const selectedCodes = chosenCodes ?? regions.map((region) => region.code)
  const allSelected = regions.length > 0 && selectedCodes.length === regions.length
  const partiallySelected = selectedCodes.length > 0 && !allSelected
  const selectedSet = useMemo(() => new Set(selectedCodes), [selectedCodes])

  useEffect(() => {
    if (selectAllRef.current) {
      selectAllRef.current.indeterminate = partiallySelected
    }
  }, [partiallySelected])

  function toggleRegion(region: Region, checked: boolean) {
    setChosenCodes((current) => {
      const selected = current ?? regions.map((item) => item.code)
      return checked
        ? [...selected, region.code]
        : selected.filter((code) => code !== region.code)
    })
  }

  function handleOpenChange(nextOpen: boolean) {
    if (!nextOpen) {
      setChosenCodes(null)
      setSubmitError(null)
    }
    onOpenChange(nextOpen)
  }

  function selectAll(checked: boolean) {
    setChosenCodes(checked ? regions.map((region) => region.code) : [])
  }

  async function handleStart() {
    if (selectedCodes.length === 0) return
    setSubmitError(null)
    try {
      await onStartScan(selectedCodes)
      handleOpenChange(false)
    } catch (error) {
      if (error instanceof ApiError && error.status === 409) {
        handleOpenChange(false)
        return
      }
      if (error instanceof ApiError && error.status === 422 && error.code === 'unknown_region') {
        setSubmitError(error.message)
        await regionsQuery.refetch()
        setChosenCodes(null)
        return
      }
      toast.error(error instanceof Error ? error.message : 'Could not start the scan.')
    }
  }

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent className="w-[calc(100%-2rem)] gap-5 sm:max-w-md">
        <DialogHeader className="pr-7">
          <DialogTitle>Select regions to scan</DialogTitle>
          <DialogDescription>
            Choose the news regions to include in this scan.
          </DialogDescription>
        </DialogHeader>

        {regionsQuery.isLoading ? (
          <div className="space-y-3" aria-label="Loading regions">
            <Skeleton className="h-11 w-full" />
            <Skeleton className="h-14 w-full" />
            <Skeleton className="h-14 w-full" />
            <Skeleton className="h-14 w-full" />
          </div>
        ) : regionsQuery.isError && regions.length === 0 ? (
          <div className="rounded-xl border border-blue-100 bg-blue-50 p-4" role="alert">
            <p className="text-sm font-semibold text-slate-900">Could not load regions</p>
            <p className="mt-1 text-sm text-slate-600">{regionsQuery.error.message}</p>
            <Button
              className="mt-3"
              variant="secondary"
              size="sm"
              onClick={() => void regionsQuery.refetch()}
            >
              <RotateCw className="h-4 w-4" aria-hidden="true" />
              Retry
            </Button>
          </div>
        ) : (
          <div className="space-y-2">
            <label
              htmlFor="select-all-regions"
              className="flex cursor-pointer items-center gap-3 rounded-lg border border-slate-200 bg-slate-50 px-3 py-3 text-sm font-semibold text-slate-800"
            >
              <input
                ref={selectAllRef}
                id="select-all-regions"
                type="checkbox"
                checked={allSelected}
                aria-checked={partiallySelected ? 'mixed' : allSelected}
                onChange={(event) => selectAll(event.target.checked)}
                className="h-4 w-4 rounded border-slate-300 accent-blue-600 focus:ring-2 focus:ring-blue-600"
              />
              Select all
            </label>

            <div className="max-h-64 space-y-2 overflow-y-auto pr-1">
              {regions.map((region) => {
                const id = `region-${region.code}`
                return (
                  <label
                    key={region.code}
                    htmlFor={id}
                    className="flex cursor-pointer items-center gap-3 rounded-lg border border-slate-200 px-3 py-3 transition-colors hover:border-blue-200 hover:bg-blue-50/60"
                  >
                    <input
                      id={id}
                      type="checkbox"
                      checked={selectedSet.has(region.code)}
                      onChange={(event) => toggleRegion(region, event.target.checked)}
                      className="h-4 w-4 rounded border-slate-300 accent-blue-600 focus:ring-2 focus:ring-blue-600"
                    />
                    <span className="flex-1 text-sm font-medium text-slate-800">{region.label}</span>
                    <Badge className="font-mono">{region.code}</Badge>
                  </label>
                )
              })}
            </div>
          </div>
        )}

        {submitError && (
          <p className="rounded-lg border border-blue-100 bg-blue-50 px-3 py-2 text-sm text-blue-900" role="alert">
            {submitError}
          </p>
        )}
        {regions.length > 0 && selectedCodes.length === 0 && (
          <p className="-mt-3 text-xs text-slate-500">Select at least one region.</p>
        )}

        <DialogFooter className="gap-2 sm:gap-2">
          <Button variant="outline" onClick={() => handleOpenChange(false)} disabled={starting}>
            Cancel
          </Button>
          <Button
            onClick={() => void handleStart()}
            disabled={starting || regionsQuery.isLoading || regions.length === 0 || selectedCodes.length === 0}
          >
            {starting && <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />}
            {starting ? 'Starting scan…' : 'Start scan'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
