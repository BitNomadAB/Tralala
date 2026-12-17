// @ts-check
import js from "@eslint/js";
import { defineConfig, globalIgnores } from "eslint/config";
import eslintConfigPrettier from "eslint-config-prettier/flat";
import { createTypeScriptImportResolver } from "eslint-import-resolver-typescript";
import { importX } from "eslint-plugin-import-x";
import jsxA11y from "eslint-plugin-jsx-a11y-x";
import reactHooks from "eslint-plugin-react-hooks";
import { reactRefresh } from "eslint-plugin-react-refresh";
import globals from "globals";
import tseslint from "typescript-eslint";

/**
 * Every enabled rule is an error. A warning that never fails a build is a warning nobody reads,
 * so shared configs that ship a rule at `warn` are promoted here instead of rule by rule.
 *
 * @param {import("eslint").Linter.Config[]} configs
 * @returns {import("eslint").Linter.Config[]}
 */
function allErrors(configs) {
  /** @param {import("eslint").Linter.RuleEntry | undefined} entry */
  const promote = (entry) => {
    if (entry === "warn" || entry === 1) return "error";
    if (Array.isArray(entry) && (entry[0] === "warn" || entry[0] === 1)) {
      return ["error", ...entry.slice(1)];
    }
    return entry;
  };
  return configs.map((config) =>
    config.rules
      ? {
          ...config,
          rules: Object.fromEntries(
            Object.entries(config.rules).map(([name, entry]) => [name, promote(entry)]),
          ),
        }
      : config,
  );
}

/**
 * The `no-restricted-syntax` entries every file in `src/` keeps, tests included. A block that sets
 * the rule replaces the list instead of adding to it, so each block spreads this one.
 *
 * @type {{ selector: string; message: string }[]}
 */
const SHARED_SYNTAX_RESTRICTIONS = [
  // The JSON guards isRecord and records have one definition, in src/lib/json.ts: a copy in a
  // module is a check that can drift from the others unnoticed. First, so json.ts can leave it out.
  {
    selector: "FunctionDeclaration[id.name=/^(isRecord|records)$/]",
    message: "Import isRecord and records from @/lib/json instead of declaring a copy.",
  },
  // One sign-out path, AuthProvider's signOutLocally(), with no file exempt. Clearing the query
  // cache drops `me` from under AuthProvider's observer, which then keeps a dead session on screen
  // while the pages keep asking with it.
  {
    selector:
      "CallExpression[callee.property.name='clear']:matches([callee.object.name=/[Qq]ueryClient$/], [callee.object.callee.name='useQueryClient'], [callee.object.callee.property.name='getQueryCache'])",
    message:
      "Sign out with useAuth().signOutLocally(); clearing the query cache detaches the session's observer and leaves a dead session on screen.",
  },
  // A test answers the API through MSW (src/tests/msw/), never by replacing the client or
  // fetch: a replaced client skips the envelope check, the JSON body and the 401 path.
  {
    selector:
      "CallExpression[callee.object.name='vi'][callee.property.name=/^(mock|doMock)$/][arguments.0.value=/lib.api/]",
    message:
      "Answer the request with an MSW handler (src/tests/msw/) instead of mocking the API client.",
  },
  {
    selector:
      "CallExpression[callee.object.name='vi'][callee.property.name='spyOn'][arguments.0.name='api']",
    message:
      "Answer the request with an MSW handler (src/tests/msw/) instead of replacing an API call.",
  },
  {
    selector:
      "CallExpression[callee.object.name='vi'][callee.property.name='stubGlobal'][arguments.0.value='fetch']",
    message: "Answer the request with an MSW handler (src/tests/msw/) instead of replacing fetch.",
  },
];

/** Why every dialog is built from src/components/ui/dialog.tsx; shared by the two rules below. */
const DIALOG_MESSAGE =
  "Build a dialog from Dialog with DialogContent or DialogFrame (@/components/ui/dialog): Escape closes it, Tab stays inside it and the focus goes back on closing (WCAG 2.1.1, 2.1.2, 2.4.3).";

/**
 * The `no-restricted-syntax` entries of the app's own files, tests left out.
 *
 * @type {{ selector: string; message: string }[]}
 */
const APP_SYNTAX_RESTRICTIONS = [
  // No dialog built by hand: a literal role="dialog" or "alertdialog", or a native <dialog>, has
  // none of the shared dialog's Escape, focus trap and focus return, so a keyboard user can be
  // stuck in it (WCAG 2.1.2).
  {
    selector:
      "JSXAttribute[name.name='role']:matches([value.value=/^\\s*(alert)?dialog\\s*$/i], [value.expression.value=/^\\s*(alert)?dialog\\s*$/i])",
    message: DIALOG_MESSAGE,
  },
  {
    selector: "JSXOpeningElement[name.name='dialog']",
    message: DIALOG_MESSAGE,
  },
  // A view that holds a person's drafts is keyed on what it shows, so a route or dialog that keeps
  // it for another Ticket, discussion or Loop starts it empty, and Save never sends a draft written
  // for the one before.
  {
    selector:
      "JSXOpeningElement[name.name=/^(TicketView|DiscussionView|LoopContent)$/]:not(:has(> JSXAttribute[name.name='key']))",
    message:
      "Give this view key={its id}: without it a draft of the Ticket, discussion or Loop shown before follows to the next one.",
  },
  // A yes or no read from a query with a default (`data?.can_close ?? false`) is the default
  // until the query answers, so a button is offered or withheld on a guess. Only a boolean
  // default on query data is caught; `?? []` or `?? ""` is as often a harmless display default.
  {
    selector:
      "LogicalExpression[operator=/^(\\?\\?|\\|\\|)$/]:matches([right.value=true], [right.value=false])[left.type='ChainExpression']:has(MemberExpression:matches([property.name='data'], [object.name='data']))",
    message:
      "Decide only once the query has answered (answered() in @/lib/answered), then read the value without a default: a default is a guess until then.",
  },
  // A query key comes from `keys` (src/lib/queryKeys.ts, re-exported by @/lib/queries): an
  // invalidation by prefix only matches when every file spells the key alike, and a literal
  // renamed in one file leaves another's data stale without a type error.
  {
    selector:
      "Property[key.name='queryKey'] > ArrayExpression, CallExpression[callee.property.name=/^(get|set)QueryData$/] > ArrayExpression:first-child",
    message:
      "Take the query key from keys in @/lib/queries (src/lib/queryKeys.ts): a literal key is spelled again in every file that reads or invalidates it.",
  },
];

const API_PATH_MESSAGE =
  "Build the address in src/lib/api from API_BASE and call it from there: a path of the API spelled outside the client stays behind when the base or the route changes.";

/**
 * A path of the API written outside src/lib/api, as a string or the start of a template. The client
 * is the one place that knows the base and the routes, the event streams' included.
 *
 * @type {{ selector: string; message: string }[]}
 */
const API_PATH_RESTRICTIONS = [
  { selector: "Literal[value=/^\\/api\\//]", message: API_PATH_MESSAGE },
  {
    selector: "TemplateLiteral > TemplateElement:first-child[value.raw=/^\\/api\\//]",
    message: API_PATH_MESSAGE,
  },
];

/**
 * A query string in a client module other than client.ts, which holds the one builder for it.
 *
 * @type {{ selector: string; message: string }[]}
 */
const QUERY_STRING_RESTRICTIONS = [
  // One rule for every query string: toQuery leaves out `undefined` and the empty text and sends
  // `false` and `0`, where a builder of a module's own picks its rule again, and a filter sends
  // something other than its type says.
  {
    selector: "NewExpression[callee.name='URLSearchParams']",
    message:
      "Build the query string with toQuery from ./client: one rule for every parameter left out or sent.",
  },
];

/** A text that starts with "Loading" or "Reading" and ends with an ellipsis: "Loading boards…". */
const LOADING_TEXT = "/^\\s*(Loading|Reading)\\b.*(…|\\.\\.\\.)\\s*$/";
const LOADING_MESSAGE =
  "Draw a Placeholder (@/components/ui/placeholder) until the query has answered (@/lib/answered): it says what loads once to a screen reader, and no view writes loading words of its own.";

/**
 * A loading text of a view's own: a string, a template or JSX text. The words live in the shared
 * placeholder, so every section waits the same way and a screen reader hears it once. Not for the
 * placeholder itself, PlanBusy, or LOADING_TEXT_NOT_YET_CONVERTED.
 *
 * @type {{ selector: string; message: string }[]}
 */
const LOADING_TEXT_RESTRICTIONS = [
  { selector: `Literal[value=${LOADING_TEXT}]`, message: LOADING_MESSAGE },
  { selector: `JSXText[value=${LOADING_TEXT}]`, message: LOADING_MESSAGE },
  {
    selector:
      "TemplateLiteral:has(> TemplateElement[value.raw=/^\\s*(Loading|Reading)\\b/]):has(> TemplateElement[tail=true][value.raw=/(…|\\.\\.\\.)\\s*$/])",
    message: LOADING_MESSAGE,
  },
];

/**
 * The `no-restricted-syntax` entries of an app file: the shared ones, the app's own, no loading text
 * of a view's own and no path of the API outside the client.
 *
 * @type {{ selector: string; message: string }[]}
 */
const APP_FILE_RESTRICTIONS = [
  ...SHARED_SYNTAX_RESTRICTIONS,
  ...APP_SYNTAX_RESTRICTIONS,
  ...LOADING_TEXT_RESTRICTIONS,
  ...API_PATH_RESTRICTIONS,
];

/**
 * The files that still write a loading text of their own, from before the shared placeholder.
 * Each Ticket of the roll-out draws the Placeholder in its area and takes its files off this list;
 * src/tests/loading-text-list.test.ts fails on a listed file that no longer has one.
 */
const LOADING_TEXT_NOT_YET_CONVERTED = [];

export default allErrors(
  defineConfig(
    globalIgnores(["dist/", "coverage/", "playwright-report/", "test-results/", "e2e/.data/"]),
    {
      // A rule is configured here or nowhere: an inline `eslint-disable` has no effect and is
      // reported, which `--max-warnings 0` turns into a failure.
      linterOptions: {
        noInlineConfig: true,
      },
    },
    {
      files: ["**/*.{js,mjs,ts,tsx}"],
      extends: [
        js.configs.recommended,
        tseslint.configs.strictTypeChecked,
        tseslint.configs.stylisticTypeChecked,
        importX.flatConfigs.recommended,
        importX.flatConfigs.typescript,
      ],
      languageOptions: {
        parserOptions: {
          projectService: true,
          tsconfigRootDir: import.meta.dirname,
        },
      },
      settings: {
        "import-x/resolver-next": [createTypeScriptImportResolver({ project: "./tsconfig.json" })],
      },
      rules: {
        "import-x/order": [
          "error",
          {
            groups: ["builtin", "external", "internal", "parent", "sibling", "index"],
            pathGroups: [{ pattern: "@/**", group: "internal" }],
            "newlines-between": "never",
            alphabetize: { order: "asc", caseInsensitive: true },
          },
        ],
        "import-x/no-cycle": ["error", { ignoreExternal: true }],
        // Off: TypeScript already checks these five (typescript-eslint, "Performance troubleshooting").
        "import-x/named": "off",
        "import-x/namespace": "off",
        "import-x/default": "off",
        "import-x/no-named-as-default-member": "off",
        "import-x/no-unresolved": "off",
        // Option: a handler returning into a void slot, e.g. `onClick={() => setOpen(false)}`.
        "@typescript-eslint/no-confusing-void-expression": [
          "error",
          { ignoreVoidReturningFunctions: true },
        ],
        // Option: strictTypeChecked's settings plus allowNumber, which interpolates predictably.
        "@typescript-eslint/restrict-template-expressions": [
          "error",
          {
            allowAny: false,
            allowBoolean: false,
            allowNever: false,
            allowNullish: false,
            allowNumber: true,
            allowRegExp: false,
          },
        ],
        // Option: `const { omitted, ...rest } = value` is how a key is left out of a copy.
        "@typescript-eslint/no-unused-vars": ["error", { ignoreRestSiblings: true }],
        // On: under verbatimModuleSyntax `import { type A } from "m"` still loads "m" at runtime;
        // TypeScript itself requires the `type` marker, so consistent-type-imports stays off.
        "@typescript-eslint/no-import-type-side-effects": "error",
        // On, for every file including tests and the API catalogue: a file past 300 lines of code
        // does several things, and each of them reads better in its own module.
        "max-lines": ["error", { max: 300, skipBlankLines: true, skipComments: true }],
      },
    },
    {
      files: ["src/**/*.{ts,tsx}"],
      extends: [
        reactHooks.configs.flat["recommended-latest"],
        reactRefresh.configs.vite(),
        jsxA11y.configs.strict,
      ],
      languageOptions: {
        globals: globals.browser,
      },
      rules: {
        // Off: autoFocus is only used to move focus into what the user just opened (WAI-ARIA dialog).
        "jsx-a11y-x/no-autofocus": "off",
        // Option: a named group may take focus, so a keyboard can scroll a box that overflows (a
        // wide code block); WCAG 2.1.1 asks for it and axe checks it (scrollable-region-focusable).
        // A tab panel may too, as the WAI-ARIA tabs pattern asks, so Tab reaches a panel with
        // nothing in it to focus (a Markdown preview).
        "jsx-a11y-x/no-noninteractive-tabindex": [
          "error",
          { tags: [], roles: ["group", "tabpanel"] },
        ],
        // On: the browser console is not the app's log; the one reporter is allowed below.
        "no-console": "error",
        // On: the shared restrictions (JSON guards, sign-out, MSW), the app's own
        // (APP_SYNTAX_RESTRICTIONS), no loading text of a view's own (LOADING_TEXT_RESTRICTIONS) and
        // no path of the API outside the client (API_PATH_RESTRICTIONS).
        "no-restricted-syntax": ["error", ...APP_FILE_RESTRICTIONS],
        // On: a value from outside (an agent's tool input, a <select>, stored JSON) is checked, not
        // asserted to be of a type, so a value the type does not allow cannot pass unnoticed.
        // `as const` stays allowed. Off below for the envelope, the feature detection and tests.
        "@typescript-eslint/consistent-type-assertions": ["error", { assertionStyle: "never" }],
        // On: Radix's dialog and alert dialog are reached only through src/components/ui/dialog.tsx
        // (exempt below), so every dialog closes on Escape, keeps Tab inside and returns the focus
        // (WCAG 2.1.1, 2.1.2, 2.4.3), and an element inside that keeps Escape gives it back.
        "no-restricted-imports": [
          "error",
          {
            paths: [
              { name: "@radix-ui/react-dialog", message: DIALOG_MESSAGE },
              { name: "@radix-ui/react-alert-dialog", message: DIALOG_MESSAGE },
              { name: "radix-ui", importNames: ["Dialog", "AlertDialog"], message: DIALOG_MESSAGE },
            ],
          },
        ],
      },
    },
    {
      // Off here only: this file is the one dialog primitive, the wrapper every dialog goes through.
      files: ["src/components/ui/dialog.tsx"],
      rules: {
        "no-restricted-imports": "off",
      },
    },
    {
      // Without the loading-text entries: the placeholder and PlanBusy are where the words that
      // something is under way belong, and the listed files are not converted yet.
      files: [
        "src/components/ui/placeholder.tsx",
        "src/features/loops/PlanBusy.tsx",
        ...LOADING_TEXT_NOT_YET_CONVERTED,
      ],
      rules: {
        "no-restricted-syntax": [
          "error",
          ...SHARED_SYNTAX_RESTRICTIONS,
          ...APP_SYNTAX_RESTRICTIONS,
          ...API_PATH_RESTRICTIONS,
        ],
      },
    },
    {
      // Without the API path entries: src/lib/api builds every address from API_BASE, and the test
      // helpers answer the paths the client sends. Test files themselves get the block below.
      files: ["src/lib/api/**/*.ts", "src/tests/**/*.{ts,tsx}"],
      rules: {
        "no-restricted-syntax": [
          "error",
          ...SHARED_SYNTAX_RESTRICTIONS,
          ...APP_SYNTAX_RESTRICTIONS,
          ...LOADING_TEXT_RESTRICTIONS,
        ],
      },
    },
    {
      // The client modules as above, and their query strings come from toQuery in client.ts
      // (QUERY_STRING_RESTRICTIONS).
      files: ["src/lib/api/**/*.ts"],
      ignores: ["src/lib/api/client.ts"],
      rules: {
        "no-restricted-syntax": [
          "error",
          ...SHARED_SYNTAX_RESTRICTIONS,
          ...APP_SYNTAX_RESTRICTIONS,
          ...LOADING_TEXT_RESTRICTIONS,
          ...QUERY_STRING_RESTRICTIONS,
        ],
      },
    },
    {
      // On here, at three: ids that travel together go as one ref (LoopRef, TicketRef, ListRef,
      // DiscussionRef in src/lib/types/refs.ts) and the rest as a named object, so a swapped id is a
      // type error instead of a request to another Ticket. Only the folders that already keep it.
      files: ["src/{lib/api,webmcp,features/discussions}/**/*.{ts,tsx}"],
      rules: { "@typescript-eslint/max-params": ["error", { max: 3 }] },
    },
    {
      // Without the dialog entries in tests: a test of a hook that looks for any open dialog
      // (useFocusRescue, useBoardChanges) draws a bare role="dialog" as its stand-in. Every other
      // entry still holds there. A test builds its fixtures with type assertions.
      files: ["src/**/*.test.{ts,tsx}"],
      rules: {
        "no-restricted-syntax": ["error", ...SHARED_SYNTAX_RESTRICTIONS],
        "@typescript-eslint/consistent-type-assertions": "off",
      },
    },
    {
      // Without the first entry, the JSON guards': this file is where isRecord and records live.
      files: ["src/lib/json.ts"],
      rules: { "no-restricted-syntax": ["error", ...APP_FILE_RESTRICTIONS.slice(1)] },
    },
    {
      // Off here and in test files: client.ts reads the server's envelope and capability.ts detects
      // the browser's WebMCP, where an assertion is the honest tool; the test helpers build fixtures.
      files: ["src/lib/api/client.ts", "src/webmcp/capability.ts", "src/tests/**/*.{ts,tsx}"],
      rules: { "@typescript-eslint/consistent-type-assertions": "off" },
    },
    {
      // console.error is how the root reports an error a boundary caught (main.tsx's onCaughtError).
      files: ["src/app/errorReporting.ts"],
      rules: {
        "no-console": ["error", { allow: ["error"] }],
      },
    },
    {
      // No type information here: the JavaScript files and playwright.config.ts are outside
      // tsconfig.json, and the journeys read the API's JSON without narrowing it, which the typed
      // rules refuse. `pnpm typecheck` still checks the journeys' types (tsc -p e2e).
      files: ["**/*.{js,mjs}", "e2e/**/*.ts", "playwright.config.ts"],
      extends: [tseslint.configs.disableTypeChecked],
      languageOptions: {
        globals: globals.node,
      },
    },
    // Last, so it wins: layout is Prettier's (`prettier --check` in `pnpm lint`), and this turns
    // off every rule that would argue with it. In this config that is only no-unexpected-multiline,
    // which guards against a missing semicolon that Prettier always inserts.
    eslintConfigPrettier,
  ),
);
