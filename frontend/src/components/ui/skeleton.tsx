import type { HTMLAttributes } from "react";
import { cn } from "../../lib/cn.ts";

/** A shimmering placeholder (instead of a spinner) while something loads. */
export function Skeleton({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return <div aria-hidden className={cn("skeleton h-4", className)} {...props} />;
}
