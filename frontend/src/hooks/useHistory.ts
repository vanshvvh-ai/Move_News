import { useQuery } from '@tanstack/react-query'
import { movementsApi, type HistoryParams } from '@/api/movements'

export function useHistory(params: HistoryParams, enabled: boolean) {
  return useQuery({
    queryKey: ['movement-history', params],
    queryFn: () => movementsApi.history(params),
    enabled,
    placeholderData: (previous) => previous,
  })
}
