export const NOT_AVAILABLE = "Not available";

function isMissingNumber(value: number | null | undefined): value is null | undefined {
  return value === null || value === undefined || !Number.isFinite(value);
}

export function formatScore(value: number | null | undefined, decimals = 2): string {
  if (isMissingNumber(value)) {
    return NOT_AVAILABLE;
  }
  return value.toFixed(decimals);
}

/**
 * Prevents misleading rounding when a score and decision threshold round to the same
 * 2-decimal string while falling on opposite sides (e.g. 0.704 vs 0.700 -> 3 decimals).
 */
export function formatScoreWithThresholdPrecision(
  score: number | null | undefined,
  threshold: number | null | undefined,
): { scoreText: string; thresholdText: string; decimals: 2 | 3 } {
  if (isMissingNumber(score)) {
    return { scoreText: NOT_AVAILABLE, thresholdText: formatScore(threshold, 2), decimals: 2 };
  }
  if (isMissingNumber(threshold)) {
    return { scoreText: formatScore(score, 2), thresholdText: NOT_AVAILABLE, decimals: 2 };
  }
  const sameAtTwo = score.toFixed(2) === threshold.toFixed(2);
  const strictlyDifferent = Math.abs(score - threshold) > 1e-9;
  const decimals: 2 | 3 = sameAtTwo && strictlyDifferent ? 3 : 2;
  return {
    scoreText: score.toFixed(decimals),
    thresholdText: threshold.toFixed(decimals),
    decimals,
  };
}

export function formatPercent(value: number | null | undefined, decimals = 1): string {
  if (isMissingNumber(value)) {
    return NOT_AVAILABLE;
  }
  return `${(value * 100).toFixed(decimals)}%`;
}

export function formatCount(value: number | null | undefined): string {
  if (isMissingNumber(value)) {
    return NOT_AVAILABLE;
  }
  return new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 }).format(Math.trunc(value));
}

export function formatBytes(value: number | null | undefined): string {
  if (isMissingNumber(value)) {
    return NOT_AVAILABLE;
  }
  if (value === 0) {
    return "0 B";
  }
  const sign = value < 0 ? "-" : "";
  const abs = Math.abs(value);
  const units = ["B", "KB", "MB", "GB", "TB"];
  let idx = 0;
  let scaled = abs;
  while (scaled >= 1024 && idx < units.length - 1) {
    scaled /= 1024;
    idx += 1;
  }
  if (idx === 0) {
    return `${sign}${Math.round(scaled)} B`;
  }
  return `${sign}${scaled.toFixed(1)} ${units[idx] ?? "B"}`;
}

export function formatSignedDelta(value: number | null | undefined, decimals = 3): string {
  if (isMissingNumber(value)) {
    return NOT_AVAILABLE;
  }
  if (Object.is(value, -0) || value === 0) {
    return `+${(0).toFixed(decimals)}`;
  }
  const prefix = value > 0 ? "+" : "";
  return `${prefix}${value.toFixed(decimals)}`;
}

export function formatBucketLabel(bucket: string | null | undefined): string {
  if (bucket === null || bucket === undefined || bucket.trim() === "") {
    return NOT_AVAILABLE;
  }
  return bucket;
}

export function truncateToken(token: string | null | undefined, head = 6, tail = 4): string {
  if (token === null || token === undefined || token.trim() === "") {
    return NOT_AVAILABLE;
  }
  if (token.length <= head + tail + 1) {
    return token;
  }
  return `${token.slice(0, head)}\u2026${token.slice(-tail)}`;
}
