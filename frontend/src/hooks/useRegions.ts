import { useQuery } from '@tanstack/react-query'
import { regionsApi } from '@/api/regions'

export function useRegions(enabled: boolean) {
  return useQuery({
    queryKey: ['regions'],
    queryFn: regionsApi.list,
    enabled,
    staleTime: 5 * 60_000,
  })
}
