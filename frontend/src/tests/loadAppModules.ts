/**
 * Loads the whole app and the pages a sign-in test visits once, in a file's `beforeAll`, as a
 * browser has their chunks cached. A test that renders `App` after `vi.resetModules()` (for a fresh
 * module-level QueryClient) then only runs the modules again, and the first test of the file no
 * longer pays for reading and transforming the module graph, which takes seconds while the suite
 * runs in parallel and is no part of what the test checks.
 */
export async function loadAppModules(): Promise<void> {
  await Promise.all([
    import("@/app/App"),
    import("@/features/auth/LoginPage"),
    import("@/features/boards/DashboardPage"),
    import("@/features/settings/SettingsPage"),
  ]);
}
