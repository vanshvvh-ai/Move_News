import { useQuery } from '@tanstack/react-query'
import { movementsApi } from '@/api/movements'

export function useMovementSummary(id: number | null, enabled: boolean) {
  return useQuery({
    queryKey: ['movement-summary', id],
    queryFn: () => movementsApi.summary(id!),
    enabled: enabled && id !== null,
    retry: false,
  })
}
