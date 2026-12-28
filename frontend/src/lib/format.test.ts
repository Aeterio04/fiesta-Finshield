import { describe, expect, it } from "vitest";
import {
  formatBucketLabel,
  formatBytes,
  formatCount,
  formatPercent,
  formatScore,
  formatScoreWithThresholdPrecision,
  formatSignedDelta,
  NOT_AVAILABLE,
  truncateToken,
} from "./format";

describe("format helpers", () => {
  it("renders 'Not available' for null, undefined, and NaN", () => {
    expect(formatScore(null)).toBe(NOT_AVAILABLE);
    expect(formatScore(undefined)).toBe(NOT_AVAILABLE);
    expect(formatScore(Number.NaN)).toBe(NOT_AVAILABLE);
    expect(formatPercent(null)).toBe(NOT_AVAILABLE);
    expect(formatCount(undefined)).toBe(NOT_AVAILABLE);
    expect(formatBytes(Number.POSITIVE_INFINITY)).toBe(NOT_AVAILABLE);
    expect(formatSignedDelta(null)).toBe(NOT_AVAILABLE);
    expect(formatBucketLabel(null)).toBe(NOT_AVAILABLE);
    expect(formatBucketLabel("")).toBe(NOT_AVAILABLE);
    expect(truncateToken(null)).toBe(NOT_AVAILABLE);
  });

  it("formats zero, negative, and very large numbers cleanly", () => {
    expect(formatScore(0)).toBe("0.00");
    expect(formatScore(0.894)).toBe("0.89");
    expect(formatScore(-0.5, 2)).toBe("-0.50");

    expect(formatPercent(0)).toBe("0.0%");
    expect(formatPercent(0.0011, 2)).toBe("0.11%");
    expect(formatPercent(-0.125, 1)).toBe("-12.5%");

    expect(formatCount(0)).toBe("0");
    expect(formatCount(-42)).toBe("-42");
    expect(formatCount(1234567890)).toBe("1,234,567,890");

    expect(formatBytes(0)).toBe("0 B");
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(1843200)).toBe("1.8 MB");
    expect(formatBytes(-2048)).toBe("-2.0 KB");
    expect(formatBytes(5 * 1024 ** 4)).toBe("5.0 TB");

    expect(formatSignedDelta(0, 3)).toBe("+0.000");
    expect(formatSignedDelta(-0, 3)).toBe("+0.000");
    expect(formatSignedDelta(0.045, 3)).toBe("+0.045");
    expect(formatSignedDelta(-0.005, 3)).toBe("-0.005");
  });

  it("preserves exact bucket labels and truncates long tokens in the middle", () => {
    expect(formatBucketLabel("2022-09-07T00_to_06")).toBe("2022-09-07T00_to_06");
    expect(truncateToken("short_tok")).toBe("short_tok");
    expect(truncateToken("smpl_acct_01_a91fc03eb4d2")).toBe("smpl_a…b4d2");
  });

  it("uses 3 decimal places when score and threshold round identically at 2 decimals", () => {
    expect(formatScoreWithThresholdPrecision(0.704, 0.7)).toEqual({
      scoreText: "0.704",
      thresholdText: "0.700",
      decimals: 3,
    });
    expect(formatScoreWithThresholdPrecision(0.696, 0.7)).toEqual({
      scoreText: "0.696",
      thresholdText: "0.700",
      decimals: 3,
    });
    expect(formatScoreWithThresholdPrecision(0.85, 0.7)).toEqual({
      scoreText: "0.85",
      thresholdText: "0.70",
      decimals: 2,
    });
    expect(formatScoreWithThresholdPrecision(0.7, 0.7)).toEqual({
      scoreText: "0.70",
      thresholdText: "0.70",
      decimals: 2,
    });
    expect(formatScoreWithThresholdPrecision(null, 0.7).scoreText).toBe(NOT_AVAILABLE);
  });
});
