/**
 * Exact mapping of Gate 1 (egress_firewall.py) and Gate 2 (ingress_validator.py)
 * rule codes to plain-language labels (Task 7 Section C.2 & D).
 */

export const MESSAGE_TYPE_PLAIN: Readonly<Record<string, string>> = {
  M1: "M1 · Global model package",
  M2: "M2 · Protected model update",
  M3: "M3 · Bucketed token edges",
  M4: "M4 · Risk flag report",
  M5: "M5 · Behaviour sketch (disabled)",
  M6: "M6 · Cross-bank release hint",
};

export const REASON_PLAIN_LABELS: Readonly<Record<string, string>> = {
  // Raw field present
  FORBIDDEN_FIELD: "Raw field present",
  RAW_TOKEN_INPUT_DETECTED: "Raw field present",
  RAW_ACCOUNT_BLOCKED: "Raw field present",
  EXACT_AMOUNT_BLOCKED: "Raw field present",
  raw_account_field: "Raw field present",
  exact_amount: "Raw field present",

  // Unknown field
  NESTED_OBJECT_FORBIDDEN: "Unknown field",
  SCHEMA_ALLOWLIST_VIOLATION: "Unknown field",
  UNKNOWN_FIELD_BLOCKED: "Unknown field",
  unknown_field: "Unknown field",

  // Bad signature / peer key
  INVALID_SIGNATURE: "Bad signature",
  PAYLOAD_HASH_MISMATCH: "Bad signature",
  UNKNOWN_KEY: "Bad signature",
  REVOKED_KEY: "Bad signature",
  EXPIRED_KEY: "Bad signature",
  PEER_IDENTITY_INVALID: "Bad signature",
  PEER_IDENTITY_MISMATCH: "Bad signature",

  // Replayed message
  REPLAYED_NONCE: "Replayed message",
  REPLAY_NONCE_REJECTED: "Replayed message",
  REPLAYED_SEQUENCE: "Replayed message",

  // Stale timestamp
  STALE_TIMESTAMP: "Stale timestamp",
  FUTURE_TIMESTAMP: "Stale timestamp",

  // Version mismatch
  PROTOCOL_VERSION_MISMATCH: "Version mismatch",
  UNSUPPORTED_PROTOCOL_VERSION: "Version mismatch",
  MODEL_VERSION_MISMATCH: "Version mismatch",
  FEATURE_SCHEMA_MISMATCH: "Version mismatch",
  TOKEN_KEY_VERSION_REJECTED: "Version mismatch",
  TOKEN_PERIOD_REJECTED: "Version mismatch",
  ROUND_MISMATCH: "Version mismatch",

  // Schema invalid / disabled M5 / bounds
  INVALID_ENVELOPE: "Schema invalid",
  INVALID_PAYLOAD_TYPE: "Schema invalid",
  INVALID_KEY_TYPE: "Schema invalid",
  NON_CANONICAL_PAYLOAD: "Schema invalid",
  INVALID_TENSOR_PAYLOAD: "Schema invalid",
  INVALID_TENSOR_ELEMENT: "Schema invalid",
  MISSING_MODEL_CONTEXT: "Schema invalid",
  MISSING_TOKEN_CONTEXT: "Schema invalid",
  ENVELOPE_PAYLOAD_CONTEXT_MISMATCH: "Schema invalid",
  ENVELOPE_TOKEN_CONTEXT_MISMATCH: "Schema invalid",
  CHANNEL_MESSAGE_MISMATCH: "Schema invalid",
  CHANNEL_MISMATCH: "Schema invalid",
  RECIPIENT_MISMATCH: "Schema invalid",
  UNAPPROVED_EGRESS_MESSAGE_TYPE: "Schema invalid",
  UNAPPROVED_INGRESS_TYPE: "Schema invalid",
  M5_DISABLED: "Schema invalid",
  m5_disabled: "Schema invalid",
  NON_FINITE_VALUE: "Schema invalid",
  VALUE_OUT_OF_RANGE: "Schema invalid",
  RANGE_LIMIT_EXCEEDED: "Schema invalid",
  PAYLOAD_TOO_LARGE: "Schema invalid",
  LIST_LENGTH_EXCEEDED: "Schema invalid",
  TENSOR_DIM_EXCEEDED: "Schema invalid",
  TENSOR_SIZE_EXCEEDED: "Schema invalid",

  // Query budget exceeded
  RATE_LIMIT_EXCEEDED: "Query budget exceeded",
  QUERY_BUDGET_EXCEEDED: "Query budget exceeded",

  // Accepted events
  M1_CHECKSUM_VERIFIED: "Checksum verified",
  M2_ACCEPTED: "Model update accepted",
  M3_ACCEPTED: "Edge sketch accepted",
  M4_ACCEPTED: "Flag report accepted",
  M6_HINT_RELEASED: "Cross-bank hint released",
  ACCEPTED: "Accepted",
};

export function getPlainReasonLabel(code: string): string {
  return REASON_PLAIN_LABELS[code] ?? code.replace(/_/g, " ");
}

export function formatSecurityEventHeadline(
  bank: string,
  gate: "1" | "2" | "none",
  outcome: "passed" | "blocked" | "info",
  reasonCode: string,
): string {
  const bankName = bank.replace("bank_", "Bank ");
  if (outcome !== "blocked") {
    return getPlainReasonLabel(reasonCode);
  }
  const plain = getPlainReasonLabel(reasonCode);
  if (plain === "Replayed message") {
    return "Rejected: this message had already been received.";
  }
  if (gate === "1" && (reasonCode.includes("ACCOUNT") || reasonCode === "raw_account_field" || reasonCode === "FORBIDDEN_FIELD")) {
    return `Blocked before leaving ${bankName}: the message contained a raw account field.`;
  }
  if (gate === "1") {
    return `Blocked before leaving ${bankName}: ${plain.toLowerCase()}.`;
  }
  return `Rejected at Gate 2 (${bankName}): ${plain.toLowerCase()}.`;
}
