import { format, isValid, parseISO } from 'date-fns'
import { formatInTimeZone } from 'date-fns-tz'
import { formatCell } from './utils'

export const KOLKATA_TIME_ZONE = 'Asia/Kolkata'

export function todayInKolkata(): string {
  return formatInTimeZone(new Date(), KOLKATA_TIME_ZONE, 'yyyy-MM-dd')
}

export function formatDateText(value: string | null | undefined): string {
  const formatted = formatCell(value)
  if (formatted === 'null') return formatted
  const parsed = parseISO(formatted)
  if (!isValid(parsed)) return formatted
  return /^\d{4}-\d{2}-\d{2}$/.test(formatted)
    ? format(parsed, 'dd MMM yyyy')
    : formatInTimeZone(parsed, KOLKATA_TIME_ZONE, 'dd MMM yyyy')
}

export function formatKolkataDateTime(value: string | null | undefined): string {
  const formatted = formatCell(value)
  if (formatted === 'null') return formatted
  const parsed = parseISO(formatted)
  return isValid(parsed)
    ? formatInTimeZone(parsed, KOLKATA_TIME_ZONE, 'dd MMM yyyy, hh:mm a')
    : formatted
}
