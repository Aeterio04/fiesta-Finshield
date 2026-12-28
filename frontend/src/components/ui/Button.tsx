import React from "react";
import { Loader2 } from "lucide-react";

export type ButtonVariant = "primary" | "secondary" | "quiet" | "danger";
export type ButtonSize = "md" | "sm";

export interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  loading?: boolean;
  icon?: React.ReactNode;
}

const VARIANT_CLASSES: Record<ButtonVariant, string> = {
  primary:
    "bg-accent text-surface border border-accent hover:opacity-95 active:translate-y-px",
  secondary:
    "bg-surface text-ink border border-line-strong hover:bg-surface-sunken active:translate-y-px",
  quiet:
    "bg-transparent text-ink-muted border border-transparent hover:bg-surface-sunken hover:text-ink active:translate-y-px",
  danger:
    "bg-risk-high text-surface border border-risk-high hover:opacity-95 active:translate-y-px",
};

const SIZE_CLASSES: Record<ButtonSize, string> = {
  md: "h-8 px-3 type-table font-medium",
  sm: "h-7 px-2 type-meta font-medium",
};

export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  function Button(
    {
      variant = "secondary",
      size = "md",
      loading = false,
      disabled = false,
      icon,
      children,
      className = "",
      type = "button",
      ...rest
    },
    ref,
  ) {
    const isDisabled = disabled || loading;
    return (
      <button
        ref={ref}
        type={type}
        disabled={isDisabled}
        aria-busy={loading || undefined}
        className={[
          "relative inline-flex items-center justify-center rounded-control transition-colors duration-fast whitespace-nowrap select-none",
          "disabled:opacity-50 disabled:cursor-not-allowed disabled:transform-none",
          VARIANT_CLASSES[variant],
          SIZE_CLASSES[size],
          className,
        ].join(" ")}
        {...rest}
      >
        <span
          className={[
            "inline-flex items-center gap-1.5",
            loading ? "opacity-0" : "",
          ].join(" ")}
        >
          {icon ? <span className="inline-flex shrink-0">{icon}</span> : null}
          <span>{children}</span>
        </span>
        {loading ? (
          <span
            aria-hidden="true"
            className="absolute inset-0 inline-flex items-center justify-center"
          >
            <Loader2 className="h-4 w-4 animate-spin" strokeWidth={1.75} />
          </span>
        ) : null}
      </button>
    );
  },
);
