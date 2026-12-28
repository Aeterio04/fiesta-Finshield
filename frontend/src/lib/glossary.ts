/**
 * Shared plain-language metric & security glossary (Task 6 Section E).
 */

export type GlossaryTermId =
  | "pr_auc"
  | "recall_at_fpr"
  | "prevalence"
  | "calibration"
  | "privacy_budget"
  | "checksum";

export interface GlossaryEntry {
  id: GlossaryTermId;
  label: string;
  explanation: string;
}

export const METRIC_GLOSSARY: Readonly<Record<GlossaryTermId, GlossaryEntry>> = {
  pr_auc: {
    id: "pr_auc",
    label: "PR-AUC",
    explanation:
      "Quality of ranking fraud when fraud is rare; always compare against positive prevalence on the same split.",
  },
  recall_at_fpr: {
    id: "recall_at_fpr",
    label: "Recall at fixed FPR",
    explanation:
      "Share of fraud caught while false alarms stay at a set false-positive rate level.",
  },
  prevalence: {
    id: "prevalence",
    label: "Prevalence",
    explanation:
      "Share of records in the evaluated split that are fraud.",
  },
  calibration: {
    id: "calibration",
    label: "Calibration",
    explanation:
      "Whether a score of 0.8 is right about 80% of the time.",
  },
  privacy_budget: {
    id: "privacy_budget",
    label: "Delta and epsilon",
    explanation:
      "Privacy loss bounds for differential privacy; report record-level and client-level budgets separately.",
  },
  checksum: {
    id: "checksum",
    label: "Checksum",
    explanation:
      "Proof via SHA-256 hash that the model bundle received by a bank is the exact file approved.",
  },
};
