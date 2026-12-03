// Origin: shadcn/ui, MIT License, Copyright (c) 2023 shadcn; see NOTICE.
// Added with `pnpm dlx shadcn@latest add skeleton` (style radix-nova). What differs from shadcn's
// file, to put back after an update with the tool: `cn` comes from "@/lib/utils" (shadcn imports
// the `cn` package, which Tralala does not use), the colour is `bg-line` (shadcn's `bg-muted` has no
// colour in src/index.css), the pulse is `motion-safe:` only, and the formatting is Prettier's.
import { cn } from "@/lib/utils";

function Skeleton({ className, ...props }: React.ComponentProps<"div">) {
  return (
    <div
      data-slot="skeleton"
      className={cn("motion-safe:animate-pulse rounded-md bg-line", className)}
      {...props}
    />
  );
}

export { Skeleton };
