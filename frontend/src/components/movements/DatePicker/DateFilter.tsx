import { CalendarDays } from 'lucide-react'
import { Input } from '@/components/ui/input'

interface DateFilterProps {
  value: string
  onChange: (value: string) => void
}

export function DateFilter({ value, onChange }: DateFilterProps) {
  return (
    <label className="flex w-full items-center gap-2 sm:w-auto">
      <CalendarDays className="h-4 w-4 shrink-0 text-slate-500" aria-hidden="true" />
      <span className="sr-only">Filter movements by date</span>
      <Input
        className="w-full sm:w-44"
        type="date"
        value={value}
        onChange={(event) => onChange(event.target.value)}
      />
    </label>
  )
}
