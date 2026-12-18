import { useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { scansApi } from '@/api/scans'
import { ApiError } from '@/api/client'
import type { ScanStatus } from '@/api/models'

const STORAGE_KEY = 'move-news-scan-id'
const RUNNING_STATUSES: ScanStatus[] = ['queued', 'fetching', 'extracting', 'stopping']

function storedScanId(): string | null {
  try {
    return window.localStorage.getItem(STORAGE_KEY)
  } catch {
    return null
  }
}

function persistScanId(scanId: string): void {
  try {
    window.localStorage.setItem(STORAGE_KEY, scanId)
  } catch {
    toast.error('The scan is running, but this browser could not save its ID.')
  }
}

export function useScan() {
  const queryClient = useQueryClient()
  const [selectedScanId, setSelectedScanId] = useState<string | null>(null)
  const [savedScanId, setSavedScanId] = useState<string | null>(storedScanId)
  const notifiedDoneFor = useRef<string | null>(null)

  function rememberScan(scanId: string) {
    setSelectedScanId(scanId)
    setSavedScanId(scanId)
    persistScanId(scanId)
  }

  function clearScan(scanId?: string) {
    if (scanId && selectedScanId && scanId !== selectedScanId) return
    setSelectedScanId(null)
    setSavedScanId(null)
    queryClient.setQueryData<Awaited<ReturnType<typeof scansApi.latest>>>(
      ['scan-latest'],
      (latest) => (latest?.scan_id === scanId ? null : latest),
    )
    try {
      window.localStorage.removeItem(STORAGE_KEY)
    } catch {
      toast.error('Could not clear the saved scan ID from this browser.')
    }
  }

  const latestQuery = useQuery({
    queryKey: ['scan-latest'],
    queryFn: scansApi.latest,
    staleTime: 0,
    refetchOnWindowFocus: true,
  })

  useEffect(() => {
    const latest = latestQuery.data
    if (latest) {
      persistScanId(latest.scan_id)
    }
  }, [latestQuery.data])

  const latestScanId = latestQuery.data?.scan_id ?? null
  const scanId = selectedScanId ?? latestScanId ?? savedScanId

  const scanQuery = useQuery({
    queryKey: ['scan', scanId],
    queryFn: () => scansApi.get(scanId!),
    enabled: Boolean(scanId),
    refetchInterval: (query) =>
      query.state.data && RUNNING_STATUSES.includes(query.state.data.status)
        ? 2500
        : false,
    refetchOnWindowFocus: true,
  })

  const startMutation = useMutation({
    mutationFn: scansApi.start,
    onSuccess: (scan) => {
      rememberScan(scan.scan_id)
      notifiedDoneFor.current = null
      void queryClient.invalidateQueries({ queryKey: ['scan', scan.scan_id] })
    },
    onError: (error) => {
      if (error instanceof ApiError && error.status === 409 && error.scanId) {
        rememberScan(error.scanId)
        void queryClient.invalidateQueries({ queryKey: ['scan', error.scanId] })
        toast.info('A scan is already running.')
        return
      }
      if (error instanceof ApiError && error.status === 409) {
        toast.error(error.message)
      }
    },
  })

  const extractMutation = useMutation({
    mutationFn: (id: string) => scansApi.extract(id, 'movements'),
    onSuccess: (response) => {
      void queryClient.invalidateQueries({ queryKey: ['scan', response.scan_id] })
      toast.info('Movement extraction started.')
    },
    onError: (error) => {
      if (error instanceof ApiError && error.status === 409) {
        toast.error(error.message)
        if (scanId) void queryClient.invalidateQueries({ queryKey: ['scan', scanId] })
        return
      }
      if (error instanceof ApiError && (error.status === 400 || error.status === 501)) {
        toast.error(error.message)
        return
      }
      toast.error(error instanceof Error ? error.message : 'Could not start extraction.')
    },
  })

  const scan = scanQuery.data?.scan_id === scanId ? scanQuery.data : undefined

  useEffect(() => {
    if (scan?.status === 'done' && notifiedDoneFor.current !== scan.scan_id) {
      notifiedDoneFor.current = scan.scan_id
      toast.success('Movement extraction is complete.')
      void queryClient.invalidateQueries({ queryKey: ['movements'] })
    }
  }, [queryClient, scan])

  async function startScan(regions: string[]): Promise<void> {
    try {
      await startMutation.mutateAsync(regions)
    } catch (error) {
      if (error instanceof ApiError && error.status === 409 && error.scanId) return
      throw error
    }
  }

  return {
    scanId,
    scan,
    scanError: scanId ? scanQuery.error : null,
    isScanLoading: Boolean(scanId && scanQuery.isLoading),
    isStarting: startMutation.isPending,
    isExtracting: extractMutation.isPending,
    isRunning: Boolean(
      startMutation.isPending ||
        (scan && (RUNNING_STATUSES.includes(scan.status) || scan.status === 'fetched')) ||
        (scanId && scanQuery.isLoading),
    ),
    latestError: latestQuery.error,
    isLatestLoading: latestQuery.isLoading,
    startScan,
    clearScan,
    extractMovements: () => {
      if (scanId) extractMutation.mutate(scanId)
    },
  }
}
