/**
 * Las tarjetas de cifras de una pantalla. En pantallas grandes son una rejilla (las columnas las pone quien la usa, con `className`); en el celular, un carrusel que se desliza de lado con
 * imán (`snap`), para que las tres cifras no se coman tres pantallas de scroll vertical: se ve la primera completa y un pedazo de la siguiente, que invita a deslizar.
 */

import { cx } from "@/lib/tremor";

export function FilaDeCifras({ className, children }: { className?: string; children: React.ReactNode }) {
  return (
    <div
      className={cx(
        "-mx-4 flex snap-x snap-mandatory scroll-px-4 gap-3 overflow-x-auto px-4 pb-1 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden [&>*]:w-[82%] [&>*]:shrink-0 [&>*]:snap-start",
        "md:mx-0 md:grid md:gap-4 md:overflow-visible md:px-0 md:pb-0 md:[&>*]:w-auto",
        className
      )}
    >
      {children}
    </div>
  );
}
