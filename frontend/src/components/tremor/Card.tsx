// Tremor Card [v1.0.0]

import React from "react"
import { Slot } from "@radix-ui/react-slot"

import { cx } from "@/lib/tremor"

interface CardProps extends React.ComponentPropsWithoutRef<"div"> {
  asChild?: boolean
  /** Se eleva un poco al pasar el cursor: para las tarjetas de número, que se miran. */
  hover?: boolean
}

const Card = React.forwardRef<HTMLDivElement, CardProps>(
  ({ className, asChild, hover, ...props }, forwardedRef) => {
    const Component = asChild ? Slot : "div"
    return (
      <Component
        ref={forwardedRef}
        className={cx(
          // base
          "relative w-full rounded-xl border p-5 text-left shadow-card",
          // background color
          "bg-white dark:bg-[#090E1A]",
          // border color
          "border-gray-200/70 dark:border-gray-900",
          hover && "transition-[box-shadow,transform] duration-200 ease-out hover:-translate-y-px hover:shadow-card-hover",
          className,
        )}
        tremor-id="tremor-raw"
        {...props}
      />
    )
  },
)

Card.displayName = "Card"

export { Card, type CardProps }
