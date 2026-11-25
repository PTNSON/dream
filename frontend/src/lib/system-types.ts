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
export type CustomTool = {
  key: string;
  description: string;
  kind: "shell" | "command" | "script" | "http";
  exec: Record<string, unknown>;
  input_schema: Record<string, unknown>;
  enabled: boolean;
};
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
  custom_tools: string[];
  mcp_keys: string[];
};
export type AgentDetail = AgentConfig & {
  key: string;
  role: string;
  builtin: boolean;
  tools: string[];
  skills: string[];
  custom_tools: CustomTool[];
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
  custom_tools: CustomTool[];
  runtime: Omit<ModelProfile, "key" | "name" | "enabled"> & {
    browser_enabled: boolean;
    workers: number;
    command_enabled: boolean;
    command_mode: string;
    command_timeout: number;
    command_workdir: string;
    proxy_enabled: boolean;
    proxy_port: number;
    evidence_enabled: boolean;
    websearch_enabled: boolean;
  };
};
export type SkillFile = { path: string; size: number; kind: "file" | "directory" };
export type SkillDetail = Skill & {
  license: string;
  compatibility: string;
  mcps: string[];
  files: SkillFile[];
};
export type SkillUsage = {
  skill_name: string;
  calls: number;
  tasks: number;
  last_call: string | null;
  callers: string[];
};
export type SkillCall = {
  skill_name: string;
  agent_key: string;
  exploration_id: number | string | null;
  created_at: string;
};
export type ToolUsage = { name: string; calls: number; last_call: string | null };
export type UsageStats = {
  skills: SkillUsage[];
  recent_skill_calls: SkillCall[];
  skill_calls: SkillCall[];
  tools: ToolUsage[];
};

export type InterceptAction = "allow" | "deny" | "ask";
export type InterceptRuleInput = {
  name: string;
  enabled: boolean;
  priority: number;
  match_target: "tool_name" | "tool_input";
  match_type: "string" | "regex";
  pattern: string;
  action: InterceptAction;
  message: string;
  timeout_enabled: boolean;
  timeout_seconds: number;
  timeout_action: "allow" | "deny";
};
export type InterceptRule = InterceptRuleInput & { id: string };
export type InterceptApproval = {
  id: string;
  rule_id: string | null;
  rule_name: string;
  task_id: string | null;
  agent: string;
  tool_name: string;
  message: string;
  status: "pending" | "allowed" | "denied" | "timeout" | "cancelled";
  effective_action: "allow" | "deny" | null;
  created_at: string;
  decided_at: string | null;
  deadline: string | null;
};
