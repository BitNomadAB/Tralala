/**
 * The API's response shapes, one module per domain. Import from `@/lib/types`, not from a
 * domain module, so a type can move between domains without touching its users.
 */
export * from "./account";
export * from "./board";
export type * from "./agent";
export type * from "./attachment";
export type * from "./brief";
export type * from "./log";
export type * from "./loop";
export type * from "./generationRun";
export type * from "./summary";
export type * from "./overview";
export type * from "./card";
export type * from "./discussion";
export type * from "./find";
export type * from "./discussionRoute";
export type * from "./notes";
export type * from "./poc";
export type * from "./privateThread";
export type * from "./reference";
export type * from "./refs";
export type * from "./work";
export type * from "./workInstruction";
