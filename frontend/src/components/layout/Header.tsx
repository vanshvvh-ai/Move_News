import { History, Plane } from 'lucide-react'
import { ScanButton } from '@/components/scan/ScanButton'
import { Button } from '@/components/ui/button'

interface HeaderProps {
  scanDisabled: boolean
  scanning: boolean
  onScan: () => void
  onOpenHistory: () => void
}

export function Header({ scanDisabled, scanning, onScan, onOpenHistory }: HeaderProps) {
  return (
    <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/95 backdrop-blur">
      <div className="mx-auto flex h-16 max-w-[1440px] items-center justify-between gap-4 px-4 sm:px-6 lg:px-8">
        <a href="/" className="flex min-w-0 items-center gap-3" aria-label="Move News home">
          <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-blue-50 text-blue-700">
            <Plane className="h-5 w-5" aria-hidden="true" />
          </span>
          <span className="min-w-0">
            <span className="block truncate text-sm font-bold tracking-tight text-slate-900 sm:text-base">
              Move News
            </span>
            <span className="hidden text-xs text-slate-500 sm:block">Leadership intelligence</span>
          </span>
        </a>
        <nav className="flex items-center gap-2 sm:gap-3" aria-label="Main navigation">
          <Button
            type="button"
            onClick={onOpenHistory}
            variant="outline"
            className="h-10 border-slate-200 bg-white px-3 text-slate-700"
          >
            <History className="h-4 w-4" aria-hidden="true" />
            <span className="hidden sm:inline">History</span>
          </Button>
          <ScanButton disabled={scanDisabled} loading={scanning} onClick={onScan} />
        </nav>
      </div>
    </header>
  )
}
