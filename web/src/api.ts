/** Shapes of what the backend API returns, shared by the pages that show them. */

export type Fact = {
  id: number;
  kind: string;
  value: string;
  source_url: string;
  evidence: string;
  state: "verified" | "unverified";
};

export type Signal = {
  id: number;
  fact_id: number; // the Signal's primary Fact, which a report is filed against
  type: string;
  summary: string;
  occurred_on: string;
  source_url: string;
  evidence: string;
  state: "verified" | "unverified";
  strength: "strong" | "moderate" | "weak";
  recency: "recent" | "stale";
  corroborations: { fact_id: number; source_url: string; evidence: string }[];
};

export type OpenRole = {
  id: number;
  title: string;
  location: string;
  posting_url: string;
  source_url: string;
  evidence: string;
};

export type Tech = { id: number; name: string; source_url: string; evidence: string };

export type Contact = { role: string; name: string | null; public_url: string | null; source_url: string | null };

export type LatestMatch = {
  query: string;
  icp_name: string | null;
  score: number;
  fit_score: number;
  timing_score: number;
  explanation: string;
};

export type Company = {
  latest_match: LatestMatch | null;
  id: number;
  domain: string;
  name: string | null;
  low_data: boolean;
  facts: Fact[];
  signals: Signal[];
  open_roles: OpenRole[];
  tech_stack: Tech[];
  unverified_count: number;
  suggested_contacts: Contact[];
};

export type WatchlistItem = { company_id: number; domain: string; name: string | null };

export type Watchlist = { id: number; name: string; items: WatchlistItem[] };

/** One stored eval run; the four metric fields are null when a run had nothing to score. */
export type EvalRun = {
  id: number;
  created_at: string;
  mode: "replay" | "live";
  model: string;
  prompt_version: string;
  companies: number;
  fact_precision: number | null;
  hallucination_rate: number | null;
  freshness_accuracy: number | null;
  claim_check_pass_rate: number | null;
  details: { unlabelled_facts?: number };
  configured_model: string;
  configured_prompt_version: string;
  needs_live_run: boolean;
};

export type MetricName = "fact_precision" | "hallucination_rate" | "freshness_accuracy" | "claim_check_pass_rate";

export type FactReportCounts = {
  total: number;
  facts_reported: number;
  facts_shown: number;
  report_rate: number | null;
};

/** One row of GET /api/v1/accounts: a researched Company with the user's Account and latest Match. */
export type AccountRow = {
  company_id: number;
  name: string;
  domain: string;
  low_data: boolean;
  status: "new" | "reviewing" | "approved" | "contacted" | "dismissed";
  notes: string;
  latest_match: { score: number; fit_score: number; timing_score: number } | null;
  signal_count: number;
  hottest_signal: { type: string; summary: string; occurred_on: string } | null;
  updated_at: string;
};

/** GET /api/v1/evaluation */
export type EvaluationData = { latest: EvalRun | null; history: EvalRun[]; fact_reports: FactReportCounts };
