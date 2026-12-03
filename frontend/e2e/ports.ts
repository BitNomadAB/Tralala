import http from "node:http";

/** The port a server listens on, once `listen` has called back. */
export function listeningPort(server: http.Server): number {
  const address = server.address();
  if (address === null || typeof address === "string") {
    throw new Error("The server is not listening on a TCP port");
  }
  return address.port;
}

/**
 * A local endpoint nothing listens on: a port the system handed out a moment ago and that is free
 * again, so an agent pointed at it fails at once without a fixed number another program may hold.
 */
export async function closedEndpoint(): Promise<string> {
  const server = http.createServer();
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", () => resolve()));
  const port = listeningPort(server);
  await new Promise<void>((resolve) => server.close(() => resolve()));
  return `http://127.0.0.1:${String(port)}/v1`;
}
