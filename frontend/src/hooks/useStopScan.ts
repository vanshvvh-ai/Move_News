import { useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { ApiError } from '@/api/client'
import { scansApi } from '@/api/scans'
import type { ScanResponse } from '@/api/models'

interface UseStopScanOptions {
  onNotFound: (scanId: string) => void
}

export function useStopScan({ onNotFound }: UseStopScanOptions) {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: (scanId: string) => scansApi.stop(scanId),
    onSuccess: (response) => {
      queryClient.setQueryData<ScanResponse>(['scan', response.scan_id], (current) =>
        current
          ? {
              ...current,
              status: response.status,
              phase: response.status,
              progress_message:
                response.status === 'stopping' ? 'Stopping scan…' : 'Scan cancelled.',
            }
          : current,
      )
      void queryClient.invalidateQueries({ queryKey: ['scan', response.scan_id] })
      if (response.status === 'cancelled') {
        void queryClient.invalidateQueries({ queryKey: ['scan-latest'] })
      }
    },
    onError: (error, scanId) => {
      if (error instanceof ApiError && error.status === 409) {
        void queryClient.invalidateQueries({ queryKey: ['scan', scanId] })
        return
      }
      if (error instanceof ApiError && error.status === 404) {
        onNotFound(scanId)
        return
      }
      toast.error(error instanceof Error ? error.message : 'Could not stop the scan.')
    },
  })
}
