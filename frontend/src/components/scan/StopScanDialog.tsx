import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'

interface StopScanDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  onConfirm: () => void
  stopping: boolean
}

export function StopScanDialog({
  open,
  onOpenChange,
  onConfirm,
  stopping,
}: StopScanDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="w-[calc(100%-2rem)] sm:max-w-md">
        <DialogHeader className="pr-7">
          <DialogTitle>Stop this scan?</DialogTitle>
          <DialogDescription>
            Movements already saved will be kept.
          </DialogDescription>
        </DialogHeader>
        <DialogFooter className="gap-2 sm:gap-2">
          <Button variant="outline" onClick={() => onOpenChange(false)} disabled={stopping}>
            Keep scanning
          </Button>
          <Button onClick={onConfirm} disabled={stopping}>
            Stop scan
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
