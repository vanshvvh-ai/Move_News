import { clsx, type ClassValue } from 'clsx'
import { twMerge } from 'tailwind-merge'

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}

export function formatCell(value: string | number | null | undefined): string {
  return value == null || value === '' ? 'null' : String(value)
}
