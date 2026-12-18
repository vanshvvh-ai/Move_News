import { LoaderCircle, ScanSearch } from 'lucide-react'
import { Button } from '@/components/ui/button'

interface ScanButtonProps {
  disabled?: boolean
  loading?: boolean
  onClick: () => void
}

export function ScanButton({ disabled, loading, onClick }: ScanButtonProps) {
  return (
    <Button
      onClick={onClick}
      disabled={disabled}
      aria-label="Start a live scan"
      className="h-11 px-5 text-sm font-bold shadow-sm shadow-blue-900/15 transition-all hover:-translate-y-px hover:shadow-md hover:shadow-blue-900/20 focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:ring-offset-2 disabled:translate-y-0 disabled:opacity-55"
    >
      {loading ? (
        <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
      ) : (
        <ScanSearch className="h-4 w-4" aria-hidden="true" />
      )}
      <span>{loading ? 'Starting…' : 'Scan'}</span>
    </Button>
  )
}
