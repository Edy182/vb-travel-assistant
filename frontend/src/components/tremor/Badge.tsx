// Tremor Raw Badge [v0.0.0]

import React from "react"
import { tv, type VariantProps } from "tailwind-variants"

import { cx } from "@/lib/tremor"

const badgeVariants = tv({
  base: cx(
    "inline-flex items-center gap-x-1.5 whitespace-nowrap rounded-md px-2 py-0.5 text-xs font-medium ring-1 ring-inset",
  ),
  variants: {
    variant: {
      default: [
        "bg-blue-50 text-blue-800 ring-blue-600/20",
        "dark:bg-blue-400/10 dark:text-blue-300 dark:ring-blue-400/30",
      ],
      neutral: [
        "bg-gray-50 text-gray-700 ring-gray-500/30",
        "dark:bg-gray-400/10 dark:text-gray-300 dark:ring-gray-400/20",
      ],
      info: [
        "bg-blue-50 text-blue-700 ring-blue-600/20",
        "dark:bg-blue-400/10 dark:text-blue-400 dark:ring-blue-400/20",
      ],
      gold: [
        "bg-amber-50 text-amber-800 ring-amber-500/30",
        "dark:bg-amber-400/10 dark:text-amber-300 dark:ring-amber-400/30",
      ],
      success: [
        "bg-emerald-50 text-emerald-800 ring-emerald-600/30",
        "dark:bg-emerald-400/10 dark:text-emerald-400 dark:ring-emerald-400/20",
      ],
      error: [
        "bg-red-50 text-red-800 ring-red-600/20",
        "dark:bg-red-400/10 dark:text-red-400 dark:ring-red-400/20",
      ],
      warning: [
        "bg-yellow-50 text-yellow-800 ring-yellow-600/30",
        "dark:bg-yellow-400/10 dark:text-yellow-500 dark:ring-yellow-400/20",
      ],
    },
  },
  defaultVariants: {
    variant: "default",
  },
})

interface BadgeProps
  extends React.ComponentPropsWithoutRef<"span">,
    VariantProps<typeof badgeVariants> {
  /** Un punto de color antes del texto: el estatus se lee de lejos. */
  dot?: boolean
}

const DOT: Record<string, string> = {
  default: "bg-blue-500",
  neutral: "bg-gray-400",
  info: "bg-blue-500",
  gold: "bg-amber-500",
  success: "bg-emerald-500",
  error: "bg-red-500",
  warning: "bg-yellow-500",
}

const Badge = React.forwardRef<HTMLSpanElement, BadgeProps>(
  ({ className, variant, dot, children, ...props }: BadgeProps, forwardedRef) => {
    return (
      <span
        ref={forwardedRef}
        className={cx(badgeVariants({ variant }), className)}
        {...props}
      >
        {dot ? <span aria-hidden className={cx("size-1.5 rounded-full", DOT[variant ?? "default"])} /> : null}
        {children}
      </span>
    )
  },
)

Badge.displayName = "Badge"

export { Badge, badgeVariants, type BadgeProps }
