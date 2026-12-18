import { useMemo, useState } from 'react'
import {
  flexRender,
  getCoreRowModel,
  getSortedRowModel,
  useReactTable,
  type ColumnDef,
  type SortingState,
} from '@tanstack/react-table'
import { ArrowDown, ArrowUp, ArrowUpDown, ExternalLink, RotateCw } from 'lucide-react'
import type { Movement } from '@/api/models'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { EmptyState } from './EmptyState'
import { formatDateText, formatKolkataDateTime } from '@/lib/formatDate'
import { formatCell } from '@/lib/utils'

interface MovementsTableProps {
  data?: Movement[]
  loading: boolean
  error?: Error | null
  onRetry: () => void
  onViewSummary: (id: number) => void
  emptyTitle?: string
  emptyDescription?: string
}

function SortIcon({ sorted }: { sorted: false | 'asc' | 'desc' }) {
  if (sorted === 'asc') return <ArrowUp className="h-3.5 w-3.5" aria-hidden="true" />
  if (sorted === 'desc') return <ArrowDown className="h-3.5 w-3.5" aria-hidden="true" />
  return <ArrowUpDown className="h-3.5 w-3.5" aria-hidden="true" />
}

export function MovementsTable({
  data = [],
  loading,
  error,
  onRetry,
  onViewSummary,
  emptyTitle,
  emptyDescription,
}: MovementsTableProps) {
  const [sorting, setSorting] = useState<SortingState>([])
  const columns = useMemo<ColumnDef<Movement>[]>(
    () => [
      {
        accessorKey: 'executive_name',
        header: 'Executive',
        cell: ({ getValue }) => formatCell(getValue<string | null>()),
      },
      {
        accessorKey: 'new_role',
        header: 'New role',
        cell: ({ getValue }) => formatCell(getValue<string | null>()),
      },
      {
        accessorKey: 'company',
        header: 'Company',
        cell: ({ getValue }) => formatCell(getValue<string | null>()),
      },
      {
        accessorKey: 'change_type',
        header: 'Change type',
        cell: ({ getValue }) => formatCell(getValue<string | null>()),
      },
      {
        accessorKey: 'previous_role',
        header: 'Previous role',
        cell: ({ getValue }) => formatCell(getValue<string | null>()),
      },
      {
        accessorKey: 'previous_company',
        header: 'Previous company',
        cell: ({ getValue }) => formatCell(getValue<string | null>()),
      },
      {
        accessorKey: 'predecessor',
        header: 'Predecessor',
        cell: ({ getValue }) => formatCell(getValue<string | null>()),
      },
      {
        accessorKey: 'effective_date',
        header: 'Effective date',
        cell: ({ getValue }) => formatDateText(getValue<string | null>()),
      },
      {
        accessorKey: 'source_name',
        header: 'Source',
        cell: ({ row }) => {
          const sourceName = formatCell(row.original.source_name)
          const sourceUrl = formatCell(row.original.source_url)
          if (sourceUrl === 'null') {
            return (
              <span>
                {sourceName}
                {sourceName !== 'null' && ' · null'}
              </span>
            )
          }
          return (
            <a
              href={row.original.source_url}
              target="_blank"
              rel="noreferrer"
              onClick={(event) => event.stopPropagation()}
              className="inline-flex max-w-48 items-center gap-1 truncate font-medium text-blue-700 hover:text-blue-800 hover:underline"
              aria-label={`Open source ${sourceName} in a new tab`}
            >
              <span className="truncate">{sourceName}</span>
              <ExternalLink className="h-3 w-3 shrink-0" aria-hidden="true" />
            </a>
          )
        },
      },
      {
        accessorKey: 'published_at',
        header: 'Published',
        cell: ({ getValue }) => formatDateText(getValue<string | null>()),
      },
      {
        accessorKey: 'discovered_at',
        header: 'Discovered',
        cell: ({ getValue }) => formatKolkataDateTime(getValue<string>()),
      },
      {
        id: 'summary_action',
        header: 'Details',
        enableSorting: false,
        cell: ({ row }) => (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={() => onViewSummary(row.original.id)}
          >
            View summary
          </Button>
        ),
      },
    ],
    [onViewSummary],
  )
  // TanStack Table exposes a mutable instance for controlled sorting.
  // oxlint-disable-next-line react/incompatible-library
  const table = useReactTable({
    data,
    columns,
    state: { sorting },
    onSortingChange: setSorting,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
  })

  if (error) {
    return (
      <div className="flex min-h-52 flex-col items-center justify-center px-6 text-center" role="alert">
        <p className="font-semibold text-slate-900">Could not load movements</p>
        <p className="mt-1 max-w-lg text-sm text-slate-600">{error.message}</p>
        <Button className="mt-4" variant="secondary" size="sm" onClick={onRetry}>
          <RotateCw className="h-4 w-4" aria-hidden="true" />
          Try again
        </Button>
      </div>
    )
  }

  if (!loading && data.length === 0) {
    return <EmptyState title={emptyTitle} description={emptyDescription} />
  }

  return (
    <Table>
      <TableHeader>
        {table.getHeaderGroups().map((group) => (
          <TableRow key={group.id} className="bg-slate-50 hover:bg-slate-50">
            {group.headers.map((header) => (
              <TableHead key={header.id}>
                {header.isPlaceholder ? null : header.column.getCanSort() ? (
                  <button
                    type="button"
                    className="inline-flex items-center gap-1.5 hover:text-blue-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600"
                    onClick={header.column.getToggleSortingHandler()}
                    aria-label={`Sort by ${String(header.column.columnDef.header)}`}
                  >
                    {flexRender(header.column.columnDef.header, header.getContext())}
                    <SortIcon sorted={header.column.getIsSorted()} />
                  </button>
                ) : (
                  flexRender(header.column.columnDef.header, header.getContext())
                )}
              </TableHead>
            ))}
          </TableRow>
        ))}
      </TableHeader>
      <TableBody>
        {loading
          ? Array.from({ length: 5 }, (_, rowIndex) => (
              <TableRow key={`skeleton-${rowIndex}`}>
                {columns.map((_, columnIndex) => (
                  <TableCell key={columnIndex}>
                    <Skeleton className="h-4 w-24" />
                  </TableCell>
                ))}
              </TableRow>
            ))
          : table.getRowModel().rows.map((row) => (
              <TableRow key={row.id}>
                {row.getVisibleCells().map((cell) => (
                  <TableCell key={cell.id}>
                    {flexRender(cell.column.columnDef.cell, cell.getContext())}
                  </TableCell>
                ))}
              </TableRow>
            ))}
      </TableBody>
    </Table>
  )
}
