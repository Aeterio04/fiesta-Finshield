import React, { useRef } from "react";

export interface SegmentOption<T extends string> {
  value: T;
  label: string;
  disabled?: boolean;
}

export interface SegmentedControlProps<T extends string> {
  label: string;
  value: T;
  onChange: (next: T) => void;
  options: readonly SegmentOption<T>[];
}

export function SegmentedControl<T extends string>({
  label,
  value,
  onChange,
  options,
}: SegmentedControlProps<T>) {
  const itemRefs = useRef<Array<HTMLButtonElement | null>>([]);

  const handleKeyDown = (idx: number, e: React.KeyboardEvent<HTMLButtonElement>) => {
    const enabledIndices = options
      .map((opt, i) => (opt.disabled ? -1 : i))
      .filter((i) => i >= 0);
    if (enabledIndices.length === 0) return;

    const currentPos = enabledIndices.indexOf(idx);
    let targetIdx: number | undefined;
    if (e.key === "ArrowRight" || e.key === "ArrowDown") {
      e.preventDefault();
      targetIdx = enabledIndices[(currentPos + 1) % enabledIndices.length];
    } else if (e.key === "ArrowLeft" || e.key === "ArrowUp") {
      e.preventDefault();
      targetIdx = enabledIndices[(currentPos - 1 + enabledIndices.length) % enabledIndices.length];
    } else if (e.key === "Home") {
      e.preventDefault();
      targetIdx = enabledIndices[0];
    } else if (e.key === "End") {
      e.preventDefault();
      targetIdx = enabledIndices[enabledIndices.length - 1];
    }

    if (targetIdx !== undefined) {
      const opt = options[targetIdx];
      if (opt) {
        onChange(opt.value);
        itemRefs.current[targetIdx]?.focus();
      }
    }
  };

  return (
    <div
      role="radiogroup"
      aria-label={label}
      className="inline-flex items-center rounded-control border border-line bg-surface-sunken p-0.5"
    >
      {options.map((opt, idx) => {
        const selected = opt.value === value;
        return (
          <button
            key={opt.value}
            ref={(el) => {
              itemRefs.current[idx] = el;
            }}
            type="button"
            role="radio"
            aria-checked={selected}
            tabIndex={selected ? 0 : -1}
            disabled={opt.disabled}
            onClick={() => onChange(opt.value)}
            onKeyDown={(e) => handleKeyDown(idx, e)}
            className={[
              "h-7 px-3 rounded-control type-table font-medium transition-colors duration-fast whitespace-nowrap",
              "disabled:opacity-50 disabled:cursor-not-allowed",
              selected
                ? "bg-surface text-ink border border-line-strong"
                : "bg-transparent text-ink-muted border border-transparent hover:text-ink",
            ].join(" ")}
          >
            {opt.label}
          </button>
        );
      })}
    </div>
  );
}
