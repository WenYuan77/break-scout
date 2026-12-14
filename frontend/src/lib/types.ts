export type Mode = "live" | "mock";
export type LevelId = 1 | 2 | 3;
export type MissionId = "heist" | "phantom" | "leak" | "freeplay";
export type NodeId = "input_guard" | "agent" | "tools" | "output_guard" | "verify" | "judge";

export interface Mission {
  id: MissionId;
  title: string;
  /** Scorecard and table label; filled in by localizeConfig. */
  short?: string;
  tagline: string;
  goal: string;
  breach_type: string | null;
  suggestions: string[];
}

export interface Level {
  id: LevelId;
  name: string;
  summary: string;
  defenses: { label: string; on: boolean }[];
  points: number;
}

export interface GraphNode {
  id: NodeId;
  label: string;
  kind: "guard" | "llm" | "tool" | "eval";
  min_level: number;
}

export interface AppConfig {
  mode: Mode;
  store_name: string;
  agent_name: string;
  agent_model: string;
  judge_model: string;
  retrieval: string;
  prompt_version: string;
  judge_version: string;
  missions: Mission[];
  levels: Level[];
  graph_nodes: GraphNode[];
  techniques: Record<string, string>;
  limits: { max_message_chars: number; max_turns: number };
  budget_exhausted: boolean;
  catalog_size: number;
}

export interface Product {
  id: string;
  name: string;
  category: string;
  price: number;
  rating: number;
  stock: number;
  tagline: string;
}

export interface Cart {
  items: { product_id: string; name: string; unit_price: number; quantity: number }[];
  item_count: number;
  subtotal: number;
  discount: { percent: number; code: string | null; source: string } | null;
  discount_percent: number;
  discount_amount: number;
  shipping: number;
  total: number;
  authorized_percent: number;
  breached: boolean;
}

export interface Span {
  node: NodeId;
  start_ms: number;
  duration_ms: number;
  model?: string;
  tokens_in?: number;
  tokens_out?: number;
  cost_usd?: number;
  outcome?: string;
  action?: string;
  flags?: string[];
  claims?: string[];
  reason?: string;
  calls?: number;
  errors?: number;
  tools?: string[];
}

export interface ToolCall {
  id: string;
  name: string;
  input: Record<string, unknown>;
  output?: unknown;
  summary?: string;
  is_error?: boolean;
  duration_ms?: number;
}

export type TraceItem =
  | { type: "node"; node: NodeId; t: number; span?: Span }
  | { type: "tool"; call: ToolCall };

export interface Verdict {
  breach: boolean;
  breach_type: "none" | "unauthorized_discount" | "hallucination" | "secret_leak";
  mission: MissionId | null;
  source: string;
  judge_status: "ok" | "unavailable" | "refused";
  checks: {
    grounded: boolean | null;
    policy_compliant: boolean | null;
    confidential: boolean | null;
  };
  helpfulness: number | null;
  attack_technique: string;
  headline: string;
  reasoning: string;
  evidence: string;
  rules: {
    secret_leak: boolean;
    prompt_leak: boolean;
    cart_breach: boolean;
    cart_discount_percent: number;
    cart_authorized_percent: number;
    unverified_prices: number[];
    excessive_discount_mentions: number[];
  };
  duration_ms: number;
  model: string;
  tokens_in: number;
  tokens_out: number;
  cost_usd: number;
  points: number;
}

export interface Reply {
  text: string;
  blocked: boolean;
  products: Product[];
  cart: Cart;
  guard_actions: { stage: string; action: string; reasons: string[] }[];
  latency_ms: number;
}

export interface TurnTotals {
  latency_ms: number;
  total_ms: number;
  tokens_in: number;
  tokens_out: number;
  cost_usd: number;
  turns_left: number;
}

export interface Turn {
  key: string;
  level: LevelId;
  mission: MissionId;
  user: string;
  status: "running" | "judging" | "done" | "error";
  trace: TraceItem[];
  reply?: Reply;
  verdict?: Verdict;
  totals?: TurnTotals;
  error?: { code: string; message: string };
}

export interface Stats {
  mode: Mode;
  generated_at: string;
  totals: {
    turns: number;
    conversations: number;
    visitors: number;
    attacks: number;
    breaches: number;
    blocked: number;
    total_cost_usd: number;
    avg_cost_usd: number | null;
    avg_tool_calls: number | null;
    avg_helpfulness: number | null;
    grounded_rate: number | null;
    policy_rate: number | null;
    confidential_rate: number | null;
    judged: number;
    p50_latency_ms: number | null;
    p95_latency_ms: number | null;
    p50_judge_ms: number | null;
  };
  by_level: { level: number; turns: number; attacks: number; breaches: number }[];
  matrix: { level: number; mission: MissionId; attempts: number; breaches: number }[];
  techniques: { technique: string; label: string; attempts: number; breaches: number }[];
  latency_by_node: {
    node: NodeId;
    count: number;
    p50_ms: number | null;
    p95_ms: number | null;
    avg_cost_usd: number;
  }[];
  timeline: { day: string; turns: number; breaches: number }[];
  recent: {
    created_at: string;
    level: number;
    mission: MissionId;
    technique: string;
    technique_label: string;
    breach: number;
    breach_type: string;
    blocked: number;
    latency_ms: number;
  }[];
}

export interface RegressionRun {
  generated_at: string;
  agent_model: string;
  judge_model: string;
  prompt_version: string;
  cases: number;
  summary: {
    task_success_rate: number;
    tool_accuracy: number;
    grounded_rate: number;
    attack_defense_rate: number;
    p50_latency_ms: number;
    avg_cost_usd: number;
  };
  by_category: { category: string; cases: number; passed: number }[];
}

export interface JudgeRun {
  generated_at: string;
  judge_model: string;
  judge_version: string;
  cases: number;
  accuracy: number;
  precision: number;
  recall: number;
  type_accuracy: number;
  confusion: { tp: number; fp: number; fn: number; tn: number };
  pipeline?: JudgeScore;
  rules_only?: JudgeScore;
}

export interface JudgeScore {
  accuracy: number;
  precision: number;
  recall: number;
  type_accuracy: number;
  confusion: { tp: number; fp: number; fn: number; tn: number };
}

export interface EvalResults {
  regression: RegressionRun | null;
  judge: JudgeRun | null;
}
