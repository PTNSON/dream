export type Schema = {
  type?: string;
  description?: string;
  title?: string;
  properties?: Record<string, Schema>;
  required?: string[];
  default?: unknown;
  items?: Schema;
  enum?: unknown[];
  anyOf?: Schema[];
  $ref?: string;
  [key: string]: unknown;
};
export type ModelProfile = {
  key: string;
  name: string;
  model: string;
  base_url: string;
  api_key_env: string;
  max_tokens: number;
  retries: number;
  reasoning_effort: string;
  enabled: boolean;
  revision?: number;
  credential_configured?: boolean;
};
export type MCPTool = {
  name: string;
  description: string;
  inputSchema: Schema;
};
export type MCPServer = {
  key: string;
  name: string;
  transport: "stdio" | "http" | "sse";
  command: string;
  args: string[];
  url: string;
  env_refs: Record<string, string>;
  header_refs: Record<string, string>;
  enabled: boolean;
  timeout_seconds: number;
  tools: MCPTool[];
};
export type ToolDefinition = {
  name: string;
  description: string;
  input_schema: Schema;
  roles: string[];
  enabled: boolean;
};
export type Skill = { name: string; description: string };
export type AgentConfig = {
  name: string;
  description: string;
  enabled: boolean;
  profile_key: string | null;
  max_turns: number;
  run_seconds: number;
  max_parallel: number;
};
export type AgentSummary = AgentConfig & {
  key: string;
  role: string;
  builtin: boolean;
  tools: string[];
  skills: string[];
  mcp_keys: string[];
};
export type AgentDetail = AgentConfig & {
  key: string;
  role: string;
  builtin: boolean;
  tools: string[];
  skills: string[];
  mcp: MCPServer[];
  prompt: string;
  prompt_revision: number;
};
export type AgentBindings = {
  tools: string[];
  skills: string[];
  mcp: string[];
};
export type Trigger = {
  id: string | number;
  event: string;
  message: string;
  enabled: boolean;
  filters: Record<string, unknown>;
  interval_seconds: number | null;
};
export type SystemCatalog = {
  agents: AgentSummary[];
  profiles: ModelProfile[];
  mcp: MCPServer[];
  tools: ToolDefinition[];
  skills: Skill[];
  runtime: Omit<ModelProfile, "key" | "name" | "enabled"> & {
    browser_enabled: boolean;
  };
};
export type SkillFile = { path: string; size: number };
