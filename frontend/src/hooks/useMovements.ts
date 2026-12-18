import { useQuery } from '@tanstack/react-query'
import { movementsApi } from '@/api/movements'

export function useMovements(date: string) {
  return useQuery({
    queryKey: ['movements', date],
    queryFn: () => movementsApi.list(date),
  })
}
