import { describe, expect, it } from "vitest";
import { toQuery } from "@/lib/api/client";

describe("toQuery", () => {
  it("leaves out undefined and the empty text, and sends false and 0", () => {
    expect(toQuery({ q: undefined, label: "", overdue: false, offset: 0 })).toBe(
      "overdue=false&offset=0",
    );
  });

  it("sends the parameters in the order they are given, each as text", () => {
    expect(toQuery({ status: "active", limit: 100, include_archived: true })).toBe(
      "status=active&limit=100&include_archived=true",
    );
  });

  it("encodes a text as a form value", () => {
    expect(toQuery({ q: "a b&c=d/é?" })).toBe("q=a+b%26c%3Dd%2F%C3%A9%3F");
  });

  it("is empty when nothing is set", () => {
    expect(toQuery({})).toBe("");
    expect(toQuery({ q: undefined, status: "" })).toBe("");
  });
});
