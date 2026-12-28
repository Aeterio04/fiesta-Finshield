/**
 * Centralized plain-English feature labels and detector pattern definitions.
 * Unmapped technical feature names fall back verbatim to the raw identifier.
 * Pattern definitions match backend/graph/detectors.py rule semantics.
 */

export const FEATURE_PLAIN_LABELS: Readonly<Record<string, string>> = {
  log_amount_paid_scaled: "Scaled outbound payment amount",
  log_amount_received_scaled: "Scaled received payment amount",
  payment_currency_id: "Payment currency",
  receiving_currency_id: "Receiving currency",
  currency_pair_id: "Payment and receiving currency pair",
  currency_mismatch_flag: "Different payment and receiving currencies",
  observed_conversion_ratio: "Received-to-paid currency conversion ratio",
  payment_format_id: "Payment rail or format",
  hour_sin: "Time of day (cyclic)",
  hour_cos: "Time of day (cyclic phase)",
  day_sin: "Day of week (cyclic)",
  day_cos: "Day of week (cyclic phase)",
  self_transfer_flag: "Sender and receiver belong to the same entity",
  src_tx_count_1h: "Money sent in the last hour",
  src_tx_count_6h: "Money sent in the last 6 hours",
  src_tx_count_24h: "Money sent in the last 24 hours",
  dst_tx_count_1h: "Money received in the last hour",
  dst_tx_count_6h: "Money received in the last 6 hours",
  dst_tx_count_24h: "Money received in the last 24 hours",
  src_tx_velocity_1h: "Sender 1-hour transfer pace",
  dst_tx_velocity_1h: "Receiver 1-hour transfer pace",
  src_unique_counterparties_24h: "Distinct receivers paid by sender in 24 hours",
  dst_unique_counterparties_24h: "Distinct senders paying receiver in 24 hours",
  out_to_in_tx_count_ratio: "Ratio of outgoing to incoming transfers",
  out_to_in_volume_ratio_currency_consistent: "Outgoing vs incoming amount (same currency)",
  pass_through_ratio_1h: "Funds forwarded within 1 hour of arrival",
  pass_through_ratio_6h: "Funds forwarded within 6 hours of arrival",
  pass_through_ratio_24h: "Funds forwarded within 24 hours of arrival",
  time_since_prev_incoming_sec: "Time since previous incoming transfer",
  local_in_degree: "Incoming counterparties seen at this bank",
  local_out_degree: "Outgoing counterparties seen at this bank",
  local_unique_counterparties_24h: "Local counterparties active in 24 hours",
  local_relay_indicator: "Local incoming-then-outgoing relay pattern",
  local_flagged_neighbour_band_count: "Connected accounts previously flagged here",
  local_component_size: "Connected account group size inside this bank",
};

export function getPlainFeatureLabel(featureName: string, apiLabel?: string): string {
  const mapped = FEATURE_PLAIN_LABELS[featureName];
  if (mapped) return mapped;
  if (apiLabel && apiLabel !== featureName) return apiLabel;
  return featureName;
}

export interface PatternDefinition {
  code: string;
  label: string;
  definition: string;
}

export const PATTERN_DEFINITIONS: readonly PatternDefinition[] = [
  {
    code: "FAN-IN",
    label: "Fan-in",
    definition: "Three or more distinct accounts send to one receiver within 24 hours.",
  },
  {
    code: "FAN-OUT",
    label: "Fan-out",
    definition: "One sender pays three or more distinct receivers within 24 hours.",
  },
  {
    code: "PASS-THROUGH",
    label: "Pass-through",
    definition: "Funds arrive and leave in a strictly later time bucket with compatible amounts.",
  },
  {
    code: "CHAIN",
    label: "Chain",
    definition: "Money moves across 3 to 5 directed hops in strictly later time buckets.",
  },
  {
    code: "CYCLE",
    label: "Cycle",
    definition: "Money returns to its starting account across 3 to 5 strictly later hops.",
  },
  {
    code: "STRUCTURING",
    label: "Structuring",
    definition: "Repeated transfers fall in near-threshold amount bands (1k–50k).",
  },
  {
    code: "LINKED-COMPONENT",
    label: "Linked component",
    definition: "Weakly connected group of 3 or more tokens reported by at least 2 banks.",
  },
  {
    code: "SCATTER-GATHER",
    label: "Scatter-gather",
    definition: "Origin splits funds to 2 or more intermediaries that later pay one collector.",
  },
  {
    code: "GATHER-SCATTER",
    label: "Gather-scatter",
    definition: "Two or more sources pay one hub that later pays 2 or more targets.",
  },
  {
    code: "BIPARTITE",
    label: "Bipartite",
    definition: "One sender group makes dense transfers to a disjoint receiver group within 24 hours.",
  },
  {
    code: "STACK",
    label: "Stack",
    definition: "Multi-layer transfers progress across 3 or more strictly ordered time layers.",
  },
];

export function getPatternDefinition(rawType: string): PatternDefinition {
  const norm = rawType.trim().toUpperCase().replace(/_/g, "-");
  const found = PATTERN_DEFINITIONS.find((p) => p.code === norm);
  if (found) return found;
  return {
    code: norm,
    label: rawType,
    definition: "Cross-bank graph pattern detected over tokenised edges.",
  };
}
