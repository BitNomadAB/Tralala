import { QuietPlaceholder, SkeletonLine, SkeletonPage } from "@/components/ui/placeholder";

/**
 * The page's place while the app reads the session or loads the page's code: a page's frame, drawn
 * where the page's own will stand. It is quiet: the page's own Placeholder says what loads as soon
 * as the page is there, so a screen reader hears a cold load once, not once per step.
 */
export function PagePending() {
  return (
    <QuietPlaceholder>
      <SkeletonPage />
    </QuietPlaceholder>
  );
}

/**
 * The sign-in card's place, as the login and enrol pages draw it, while the app reads the session or
 * loads either page's code. Quiet for the same reason as `PagePending`.
 */
export function SignInPending() {
  return (
    <main className="relative flex min-h-screen items-center justify-center px-4">
      <QuietPlaceholder className="card-surface w-full max-w-sm p-7">
        <SkeletonLine className="h-9 w-32" />
        <SkeletonLine className="w-2/3" />
        <SkeletonLine className="h-9" />
        <SkeletonLine className="h-9" />
        <SkeletonLine className="h-9 w-24 self-end" />
      </QuietPlaceholder>
    </main>
  );
}
