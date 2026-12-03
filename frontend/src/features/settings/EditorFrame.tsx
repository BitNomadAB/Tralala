import { ArrowLeft } from "lucide-react";
import type { ReactNode } from "react";
import { ButtonLink } from "@/components/ui/button-link";
import {
  Placeholder,
  QuietPlaceholder,
  SkeletonForm,
  SkeletonHeading,
} from "@/components/ui/placeholder";

/**
 * An editor page under Settings (an agent, a board template, a role template): the way back to
 * Settings, the page's title, what the record is, and the form under them. `heading` is the h1;
 * `children` is the form and its dialogs.
 */
export function EditorFrame({
  heading,
  description,
  children,
}: {
  heading: ReactNode;
  description: string;
  children: ReactNode;
}) {
  return (
    <section className="flex max-w-3xl flex-col gap-6">
      <div>
        <ButtonLink to="/settings" variant="back" size="none">
          <ArrowLeft size={14} aria-hidden="true" /> Settings
        </ButtonLink>
        {heading}
        <p className="text-xs text-[var(--muted-foreground)]">{description}</p>
      </div>
      {children}
    </section>
  );
}

/**
 * The editor's frame while what it edits loads: the way back and the description stand, the title
 * is a placeholder that says what loads (`what`), and the form of `fields` fields a silent one.
 */
export function EditorPending({
  what,
  description,
  fields,
}: {
  what: string;
  description: string;
  fields: number;
}) {
  return (
    <EditorFrame
      heading={
        <Placeholder what={what} className="mt-1">
          <SkeletonHeading className="w-56" />
        </Placeholder>
      }
      description={description}
    >
      <QuietPlaceholder>
        <SkeletonForm fields={fields} />
      </QuietPlaceholder>
    </EditorFrame>
  );
}
