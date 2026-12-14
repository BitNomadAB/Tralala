/** The server's `422 title_invalid` for a title that names a file, shaped as the service sends it. */
export const TITLE_INVALID = {
  status: 422,
  code: "title_invalid",
  message: "The title must be a few plain words for people: looks like a file path (Banner.tsx).",
  details: {
    field: "title",
    errors: ["title: looks like a file path (Banner.tsx)."],
    error_count: 1,
    fields: [{ field: "title", rule: "file_path" }],
  },
};
