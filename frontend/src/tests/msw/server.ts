import { HttpResponse, http } from "msw";
import { setupServer } from "msw/node";
import { apiPath } from "./envelope";

/**
 * The one route every test may meet without asking: the root's error handler
 * (`app/errorReporting.ts`) tells the server about every error a boundary catches, so a test that
 * shows an error fallback sends it. The server answers it with no body, as the backend does; a test
 * that looks at the reports or makes them fail installs its own handler with `server.use(...)`.
 */
export const clientErrorsAccepted = http.post(
  apiPath("/log/client-errors"),
  () => new HttpResponse(null, { status: 204 }),
);

/**
 * The network every test file runs against: `src/tests/setup.ts` starts it with unhandled requests
 * as errors and drops each test's handlers afterwards. Beyond the error reports above it starts with
 * no handlers on purpose, so a request a test did not plan for fails instead of meeting a generic
 * answer; a test installs what it needs with `server.use(...)`.
 */
export const server = setupServer(clientErrorsAccepted);
