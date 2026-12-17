import { describe, expectTypeOf, it } from "vitest";
import {
  api,
  type AgentCreateInput,
  type AgentPatch,
  type BoardTemplateInput,
  type BoardTemplatePatch,
  type RoleTemplateCreateInput,
  type RoleTemplatePatch,
} from "@/lib/api";
import type { ConnectionType } from "@/lib/types";

describe("create inputs and patches", () => {
  it("makes creating an agent name its endpoint and leaves no stored key to clear", () => {
    expectTypeOf<Parameters<typeof api.createAgent>[0]>().toEqualTypeOf<AgentCreateInput>();
    expectTypeOf<Parameters<typeof api.updateAgent>[1]>().toEqualTypeOf<AgentPatch>();
    expectTypeOf<Pick<AgentCreateInput, "name" | "connection_type" | "base_url">>().toEqualTypeOf<{
      name: string;
      connection_type: ConnectionType;
      base_url: string;
    }>();
    expectTypeOf<Record<string, never>>().not.toExtend<AgentCreateInput>();
    expectTypeOf<AgentCreateInput>().not.toHaveProperty("clear_api_key");
    expectTypeOf<AgentPatch>().toHaveProperty("clear_api_key");
    expectTypeOf<Record<string, never>>().toExtend<AgentPatch>();
  });

  it("makes creating a role template name it and give its prompt", () => {
    expectTypeOf<
      Parameters<typeof api.createRoleTemplate>[0]
    >().toEqualTypeOf<RoleTemplateCreateInput>();
    expectTypeOf<Parameters<typeof api.updateRoleTemplate>[1]>().toEqualTypeOf<RoleTemplatePatch>();
    expectTypeOf<Pick<RoleTemplateCreateInput, "name" | "system_prompt">>().toEqualTypeOf<{
      name: string;
      system_prompt: string;
    }>();
    expectTypeOf<Record<string, never>>().not.toExtend<RoleTemplateCreateInput>();
    expectTypeOf<Record<string, never>>().toExtend<RoleTemplatePatch>();
  });

  it("makes creating a board template name it and lets a change leave every field out", () => {
    expectTypeOf<Parameters<typeof api.createTemplate>[0]>().toEqualTypeOf<BoardTemplateInput>();
    expectTypeOf<Parameters<typeof api.updateTemplate>[1]>().toEqualTypeOf<BoardTemplatePatch>();
    expectTypeOf<Record<string, never>>().not.toExtend<BoardTemplateInput>();
    expectTypeOf<Record<string, never>>().toExtend<BoardTemplatePatch>();
  });
});
