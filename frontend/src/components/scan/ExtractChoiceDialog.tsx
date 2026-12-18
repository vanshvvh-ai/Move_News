import { ArrowRight, Plane, Sparkles } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'

interface ExtractChoiceDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  onExtractMovements: () => void
  loading: boolean
}

export function ExtractChoiceDialog({
  open,
  onOpenChange,
  onExtractMovements,
  loading,
}: ExtractChoiceDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <span className="mb-1 flex h-11 w-11 items-center justify-center rounded-xl bg-blue-50 text-blue-700">
            <Sparkles className="h-5 w-5" aria-hidden="true" />
          </span>
          <DialogTitle>Choose what to extract</DialogTitle>
          <DialogDescription>
            Headlines have been scored. Choose what you would like to extract.
          </DialogDescription>
        </DialogHeader>
        <div className="mt-2 grid gap-3">
          <button
            type="button"
            disabled={loading}
            onClick={onExtractMovements}
            className="group flex items-center gap-4 rounded-xl border border-blue-200 bg-blue-50/70 p-4 text-left transition-colors hover:border-blue-600 hover:bg-blue-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 disabled:opacity-60"
          >
            <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-lg bg-white text-blue-700 shadow-sm">
              <Plane className="h-5 w-5" aria-hidden="true" />
            </span>
            <span className="min-w-0 flex-1">
              <span className="block font-semibold text-slate-900">Movements</span>
              <span className="mt-0.5 block text-sm text-slate-600">
                Extract aviation leadership changes
              </span>
            </span>
            <ArrowRight className="h-4 w-4 text-blue-700 transition-transform group-hover:translate-x-0.5" aria-hidden="true" />
          </button>
          <div className="flex items-center gap-4 rounded-xl border border-slate-200 bg-white p-4 opacity-70">
            <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-lg bg-slate-50 text-slate-500">
              <Sparkles className="h-5 w-5" aria-hidden="true" />
            </span>
            <span className="min-w-0 flex-1">
              <span className="block font-semibold text-slate-700">News</span>
              <span className="mt-0.5 block text-sm text-slate-500">General aviation news extraction</span>
            </span>
            <Badge className="border-slate-200 bg-slate-100 text-slate-600">Coming soon</Badge>
          </div>
        </div>
        <Button className="mt-1 w-full" onClick={onExtractMovements} disabled={loading}>
          {loading ? 'Starting extraction…' : 'Extract movements'}
        </Button>
      </DialogContent>
    </Dialog>
  )
}
