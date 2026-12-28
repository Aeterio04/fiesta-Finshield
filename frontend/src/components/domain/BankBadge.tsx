
export type BankLetter = "A" | "B" | "C" | "D";

export interface BankBadgeProps {
  bank: string;
  showName?: boolean;
}

const BANK_BG: Record<BankLetter, string> = {
  A: "bg-bank-a",
  B: "bg-bank-b",
  C: "bg-bank-c",
  D: "bg-bank-d",
};

export function normalizeBankLetter(bank: string): BankLetter {
  const upper = bank.trim().toUpperCase();
  if (upper.endsWith("A") || upper === "BANK_A") return "A";
  if (upper.endsWith("B") || upper === "BANK_B") return "B";
  if (upper.endsWith("C") || upper === "BANK_C") return "C";
  return "D";
}

export function BankBadge({ bank, showName = false }: BankBadgeProps) {
  const letter = normalizeBankLetter(bank);
  return (
    <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
      <span
        aria-hidden={showName ? "true" : undefined}
        className={[
          "inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-control type-meta font-semibold text-surface",
          BANK_BG[letter],
        ].join(" ")}
      >
        {letter}
      </span>
      {showName ? (
        <span className="type-table text-ink">Bank {letter}</span>
      ) : (
        <span className="sr-only">Bank {letter}</span>
      )}
    </span>
  );
}
