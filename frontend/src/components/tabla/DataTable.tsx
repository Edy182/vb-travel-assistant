"use client"

import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeaderCell,
  TableRow,
} from "@/components/tremor/Table"
import { cx } from "@/lib/tremor"
import * as React from "react"

import { DataTablePagination } from "./DataTablePagination"


import {
  ColumnDef,
  Row,
  flexRender,
  getCoreRowModel,
  getFilteredRowModel,
  getPaginationRowModel,
  getSortedRowModel,
  useReactTable,
} from "@tanstack/react-table"

interface DataTableProps<TData> {
  columns: ColumnDef<TData>[]
  data: TData[]
  onRowClick?: (row: Row<TData>) => void
  /** En el celular (bajo `md`) cada fila es una tarjeta con lo que esta función dibuje; la tabla queda para pantallas grandes. */
  tarjeta?: (fila: TData) => React.ReactNode
}

export function DataTable<TData>({ columns, data, tarjeta }: DataTableProps<TData>) {
  const pageSize = 20
  const table = useReactTable({
    data,
    columns,
    initialState: {
      pagination: {
        pageIndex: 0,
        pageSize: pageSize,
      },
    },
    getFilteredRowModel: getFilteredRowModel(),
    getPaginationRowModel: getPaginationRowModel(),
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
  })

  return (
    <>
      <div className="space-y-3">
        {tarjeta ? (
          <div className="space-y-2.5 md:hidden">
            {table.getRowModel().rows.length ? (
              table.getRowModel().rows.map((row) => (
                <div key={row.id} className="rounded-xl border border-gray-200/70 bg-white p-3.5 shadow-sm dark:border-gray-800 dark:bg-gray-950">
                  {tarjeta(row.original)}
                </div>
              ))
            ) : (
              <p className="rounded-xl border border-gray-200/70 bg-white p-6 text-center text-sm text-gray-500">Sin resultados.</p>
            )}
          </div>
        ) : null}
        <div className={cx("relative overflow-hidden overflow-x-auto rounded-xl border border-gray-200/70 bg-white shadow-card dark:border-gray-800 dark:bg-gray-950", tarjeta && "max-md:hidden")}>
          <Table>
            <TableHead>
              {table.getHeaderGroups().map((headerGroup) => (
                <TableRow
                  key={headerGroup.id}
                  className="border-b border-gray-200/80 dark:border-gray-800"
                >
                  {headerGroup.headers.map((header) => (
                    <TableHeaderCell
                      key={header.id}
                      className={cx(
                        "whitespace-nowrap",
                        header.column.columnDef.meta?.className,
                      )}
                    >
                      {flexRender(
                        header.column.columnDef.header,
                        header.getContext(),
                      )}
                    </TableHeaderCell>
                  ))}
                </TableRow>
              ))}
            </TableHead>
            <TableBody>
              {table.getRowModel().rows?.length ? (
                table.getRowModel().rows.map((row) => (
                  <TableRow
                    key={row.id}
                    className="group select-none hover:bg-gray-50 hover:dark:bg-gray-900"
                  >
                    {row.getVisibleCells().map((cell) => (
                      <TableCell
                        key={cell.id}
                        className={cx(
                          "relative whitespace-nowrap text-gray-700 first:w-10 dark:text-gray-300",
                          cell.column.columnDef.meta?.className,
                        )}
                      >
                        {flexRender(
                          cell.column.columnDef.cell,
                          cell.getContext(),
                        )}
                      </TableCell>
                    ))}
                  </TableRow>
                ))
              ) : (
                <TableRow>
                  <TableCell
                    colSpan={columns.length}
                    className="h-24 text-center"
                  >
                    Sin resultados.
                  </TableCell>
                </TableRow>
              )}
            </TableBody>
          </Table>
        </div>
        <DataTablePagination table={table} pageSize={pageSize} />
      </div>
    </>
  )
}
