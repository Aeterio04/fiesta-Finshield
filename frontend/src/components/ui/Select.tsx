import React, { useId } from "react";

export interface SelectOption {
  value: string;
  label: string;
}

export interface SelectProps
  extends Omit<React.SelectHTMLAttributes<HTMLSelectElement>, "children"> {
  label: string;
  options: readonly SelectOption[];
  helpText?: string;
  error?: string;
  hideLabel?: boolean;
}

export const Select = React.forwardRef<HTMLSelectElement, SelectProps>(
  function Select(
    { label, options, helpText, error, hideLabel = false, id, className = "", ...rest },
    ref,
  ) {
    const autoId = useId();
    const selectId = id ?? autoId;
    const descId = `${selectId}-desc`;
    const hasDesc = Boolean(error || helpText);

    return (
      <div className="flex flex-col gap-1">
        <label
          htmlFor={selectId}
          className={hideLabel ? "sr-only" : "type-table font-medium text-ink"}
        >
          {label}
        </label>
        <select
          ref={ref}
          id={selectId}
          aria-invalid={Boolean(error) || undefined}
          aria-describedby={hasDesc ? descId : undefined}
          className={[
            "h-8 rounded-control border bg-surface px-2 type-table text-ink",
            "transition-colors duration-fast disabled:bg-surface-sunken disabled:text-ink-muted disabled:cursor-not-allowed",
            error ? "border-risk-high" : "border-line-strong hover:border-ink-muted",
            className,
          ].join(" ")}
          {...rest}
        >
          {options.map((opt) => (
            <option key={opt.value} value={opt.value}>
              {opt.label}
            </option>
          ))}
        </select>
        {error ? (
          <p id={descId} className="type-meta text-risk-high">
            {error}
          </p>
        ) : helpText ? (
          <p id={descId} className="type-meta text-ink-muted">
            {helpText}
          </p>
        ) : null}
      </div>
    );
  },
);
