import type { FindResult } from "../types";
import { json, request } from "./client";

/**
 * Find across the boards a person may read (`GET /find`): the text is read as an id or as words,
 * 1 to 200 characters; blank text is refused with 422. `signal` aborts a request whose answer is
 * no longer wanted.
 */
export const findApi = {
  async find(text: string, signal?: AbortSignal): Promise<FindResult> {
    const query = new URLSearchParams({ q: text });
    return json(await request<FindResult>(`/find?${query.toString()}`, { signal }));
  },
};
