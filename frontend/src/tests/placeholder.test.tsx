import { readFileSync } from "node:fs";
import { join } from "node:path";
import { render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { AnnouncerProvider } from "@/components/ui/announcer";
import {
  Placeholder,
  QuietPlaceholder,
  SkeletonCard,
  SkeletonColumns,
  SkeletonCrumbs,
  SkeletonDetail,
  SkeletonForm,
  SkeletonHeading,
  SkeletonLine,
  SkeletonPage,
  SkeletonRows,
  SkeletonTabs,
} from "@/components/ui/placeholder";
import { Skeleton } from "@/components/ui/skeleton";
import { AnnounceContext, type Announce } from "@/components/ui/useAnnounce";
import { contrastRatio, parseHex, type Rgb } from "@/lib/contrast";
import { announcer } from "./announcer";

function shapes(container: HTMLElement, shape: string): Element[] {
  return [...container.querySelectorAll(`[data-shape="${shape}"]`)];
}

describe("Skeleton", () => {
  it("keeps shadcn's slot, pulses only under motion-safe and uses Tralala's line colour", () => {
    const { container } = render(<Skeleton className="h-4" />);
    const block = container.firstElementChild;
    expect(block).toHaveAttribute("data-slot", "skeleton");
    expect(block).toHaveClass("motion-safe:animate-pulse", "bg-line", "rounded-md", "h-4");
    expect(block).not.toHaveClass("animate-pulse");
    expect(block?.className).not.toMatch(/bg-(muted|accent)\b/);
  });
});

describe("the shapes", () => {
  it("draws a line of text whose width the caller sets", () => {
    const { container } = render(<SkeletonLine className="w-2/3" />);
    const [line] = shapes(container, "line");
    expect(line).toHaveClass("h-4", "w-2/3");
    expect(line).not.toHaveClass("w-full");
  });

  it("draws a list of as many rows as asked", () => {
    const { container } = render(<SkeletonRows count={4} />);
    expect(shapes(container, "rows")).toHaveLength(1);
    expect(shapes(container, "row")).toHaveLength(4);
  });

  it("draws no rows for a count of nothing", () => {
    const { container } = render(<SkeletonRows count={0} />);
    expect(shapes(container, "row")).toHaveLength(0);
  });

  it("draws a card as a bordered surface with a title and two lines", () => {
    const { container } = render(<SkeletonCard />);
    const [card] = shapes(container, "card");
    expect(card).toHaveClass("border", "rounded-lg");
    expect(card?.querySelectorAll('[data-slot="skeleton"]')).toHaveLength(3);
  });
});

describe("the shapes of a page's frame", () => {
  it("draws a heading as a taller line whose width the caller may set", () => {
    const { container } = render(<SkeletonHeading className="w-56" />);
    const [heading] = shapes(container, "heading");
    expect(heading).toHaveClass("h-7", "w-56");
  });

  it("draws as many crumbs as asked, with a slash between two and none before the first", () => {
    const { container } = render(<SkeletonCrumbs count={3} />);
    expect(shapes(container, "crumb")).toHaveLength(3);
    expect(container.textContent).toBe("//");
  });

  it("draws the tabs with their labels and underlines the selected one only", () => {
    const { container } = render(<SkeletonTabs labels={["Kanban", "Plan"]} selected="Plan" />);
    const [tabs] = shapes(container, "tabs");
    expect(tabs?.textContent).toBe("KanbanPlan");
    const selected = container.querySelectorAll("[data-selected]");
    expect([...selected].map((tab) => tab.textContent)).toEqual(["Plan"]);
    // Drawn, never pressed: no tab role, no button, nothing a keyboard reaches.
    expect(container.querySelector('button, [role="tab"], [tabindex]')).toBeNull();
  });

  it("draws a form with its fields and its row of buttons", () => {
    const { container } = render(<SkeletonForm fields={3} />);
    expect(shapes(container, "form")).toHaveLength(1);
    expect(shapes(container, "field")).toHaveLength(3);
  });

  it("draws a Kanban's columns", () => {
    const { container } = render(<SkeletonColumns count={3} />);
    expect(shapes(container, "column")).toHaveLength(3);
  });

  it("draws a record with its head, its main column and its rail", () => {
    const { container } = render(<SkeletonDetail host="page" />);
    const [detail] = shapes(container, "detail");
    expect(detail?.querySelector('[data-shape="heading"]')).not.toBeNull();
    expect(detail?.querySelector('[data-shape="card"]')).not.toBeNull();
    expect(detail?.querySelector('[data-shape="rows"]')).not.toBeNull();
  });

  it("draws a page whose kind is not known as a title, a line and two cards", () => {
    const { container } = render(<SkeletonPage />);
    expect(shapes(container, "heading")).toHaveLength(1);
    expect(shapes(container, "card")).toHaveLength(2);
  });
});

describe("QuietPlaceholder", () => {
  it("is busy and hides its shapes, but has no line and announces nothing", () => {
    const announce = vi.fn<Announce>();
    const { container } = render(
      <AnnounceContext.Provider value={announce}>
        <QuietPlaceholder>
          <SkeletonCrumbs count={2} />
        </QuietPlaceholder>
      </AnnounceContext.Provider>,
    );
    const section = container.querySelector('[data-slot="placeholder"]');
    expect(section).toHaveAttribute("aria-busy", "true");
    expect(section?.firstElementChild).toHaveAttribute("aria-hidden", "true");
    expect(container.querySelector(".sr-only")).toBeNull();
    expect(announce).not.toHaveBeenCalled();
  });

  it("needs no announcer, so the app's frame draws it outside one", () => {
    const { container } = render(
      <QuietPlaceholder>
        <SkeletonPage />
      </QuietPlaceholder>,
    );
    expect(container.querySelector('[aria-busy="true"]')).not.toBeNull();
  });
});

describe("Placeholder", () => {
  it("is a busy section whose shapes a screen reader skips and whose one line says what loads", () => {
    const { container } = render(
      <AnnouncerProvider>
        <Placeholder what="the Tickets">
          <SkeletonRows count={3} />
        </Placeholder>
      </AnnouncerProvider>,
    );
    const section = container.querySelector('[data-slot="placeholder"]');
    expect(section).toHaveAttribute("aria-busy", "true");
    const hidden = section?.querySelector('[aria-hidden="true"]');
    expect(hidden?.querySelectorAll('[data-slot="skeleton"]')).toHaveLength(3);
    const line = screen.getByText("Loading the Tickets…");
    expect(line).toHaveClass("sr-only");
    expect(hidden).not.toContainElement(line);
  });

  it("has the announcer read the line as it appears", async () => {
    render(
      <AnnouncerProvider>
        <Placeholder what="the notes">
          <SkeletonLine />
        </Placeholder>
      </AnnouncerProvider>,
    );
    await waitFor(() => {
      expect(announcer()).toHaveTextContent("Loading the notes…");
    });
  });

  it("announces once, not again when the section draws again", () => {
    const announce = vi.fn<Announce>();
    const view = (
      <AnnounceContext.Provider value={announce}>
        <Placeholder what="the Loop">
          <SkeletonCard />
        </Placeholder>
      </AnnounceContext.Provider>
    );
    const { rerender } = render(view);
    rerender(view);
    rerender(view);
    expect(announce).toHaveBeenCalledTimes(1);
    expect(announce).toHaveBeenCalledWith("Loading the Loop…", undefined);
  });
});

// The placeholder's colour is --border (Tailwind's `line`): it must be seen against the page and
// against both card surfaces in every palette, where --accent is a strong highlight instead.
const css = readFileSync(join(import.meta.dirname, "../index.css"), "utf8");
const PALETTES: Record<string, string[]> = {
  "CareNomad dark": [":root"],
  "CareNomad light": [":root", ':root[data-theme="light"]'],
  "MatchMap dark": [":root", ':root[data-theme-kit="matchmap"]'],
  "MatchMap light": [
    ":root",
    ':root[data-theme="light"]',
    ':root[data-theme-kit="matchmap"]',
    ':root[data-theme-kit="matchmap"][data-theme="light"]',
  ],
  "Classic dark": [":root", ':root[data-theme-kit="classic"]'],
  "Classic light": [
    ":root",
    ':root[data-theme="light"]',
    ':root[data-theme-kit="classic"]',
    ':root[data-theme-kit="classic"][data-theme="light"]',
  ],
};
/** A step a person sees between two quiet surfaces; the placeholder carries no text. */
const VISIBLE_STEP = 1.15;

function tokens(selectors: string[]): Map<string, Rgb> {
  const found = new Map<string, Rgb>();
  for (const selector of selectors) {
    const start = css.indexOf(`\n${selector} {\n`);
    const body = css.slice(start, css.indexOf("\n}", start));
    for (const [, name = "", value = ""] of body.matchAll(/--([\w-]+):\s*(#[0-9a-fA-F]{6});/g)) {
      const rgb = parseHex(value);
      if (rgb) found.set(name, rgb);
    }
  }
  return found;
}

describe.each(Object.keys(PALETTES))("the placeholder colour in %s", (name) => {
  it("stands out from the page and both surfaces", () => {
    const palette = tokens(PALETTES[name] ?? []);
    const line = palette.get("border");
    expect(line).toBeDefined();
    const weak = ["background", "surface", "surface-raised"].filter((ground) => {
      const other = palette.get(ground);
      return !line || !other || contrastRatio(line, other) < VISIBLE_STEP;
    });
    expect(weak).toEqual([]);
  });
});
