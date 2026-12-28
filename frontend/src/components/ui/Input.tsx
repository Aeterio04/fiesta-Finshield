import React, { useId } from "react";

export interface InputProps extends React.InputHTMLAttributes<HTMLInputElement> {
  label: string;
  helpText?: string;
  error?: string;
  leadingIcon?: React.ReactNode;
}

export const Input = React.forwardRef<HTMLInputElement, InputProps>(function Input(
  { label, helpText, error, leadingIcon, id, className = "", ...rest },
  ref,
) {
  const autoId = useId();
  const inputId = id ?? autoId;
  const describedById = `${inputId}-desc`;
  const hasDescription = Boolean(error || helpText);

  return (
    <div className="flex flex-col gap-1">
      <label htmlFor={inputId} className="type-table font-medium text-ink">
        {label}
      </label>
      <div className="relative flex items-center">
        {leadingIcon ? (
          <span className="pointer-events-none absolute left-2.5 text-ink-muted">
            {leadingIcon}
          </span>
        ) : null}
        <input
          ref={ref}
          id={inputId}
          aria-invalid={Boolean(error) || undefined}
          aria-describedby={hasDescription ? describedById : undefined}
          className={[
            "h-8 w-full rounded-control border bg-surface px-3 type-body text-ink placeholder:text-ink-faint",
            "transition-colors duration-fast disabled:bg-surface-sunken disabled:text-ink-muted disabled:cursor-not-allowed",
            leadingIcon ? "pl-8" : "",
            error ? "border-risk-high" : "border-line-strong hover:border-ink-muted",
            className,
          ].join(" ")}
          {...rest}
        />
      </div>
      {error ? (
        <p id={describedById} className="type-meta text-risk-high">
          {error}
        </p>
      ) : helpText ? (
        <p id={describedById} className="type-meta text-ink-muted">
          {helpText}
        </p>
      ) : null}
    </div>
  );
});
