import React from "react";
import { Tooltip } from "./Tooltip";

export interface IconButtonProps
  extends Omit<React.ButtonHTMLAttributes<HTMLButtonElement>, "aria-label"> {
  label: string;
  variant?: "secondary" | "quiet";
  icon: React.ReactNode;
}

export const IconButton = React.forwardRef<HTMLButtonElement, IconButtonProps>(
  function IconButton(
    { label, variant = "quiet", icon, className = "", type = "button", ...rest },
    ref,
  ) {
    const variantCls =
      variant === "secondary"
        ? "bg-surface border border-line-strong text-ink hover:bg-surface-sunken"
        : "bg-transparent border border-transparent text-ink-muted hover:bg-surface-sunken hover:text-ink";

    return (
      <Tooltip content={label}>
        <button
          ref={ref}
          type={type}
          aria-label={label}
          className={[
            "inline-flex h-8 w-8 items-center justify-center rounded-control transition-colors duration-fast",
            "active:translate-y-px disabled:opacity-50 disabled:cursor-not-allowed",
            variantCls,
            className,
          ].join(" ")}
          {...rest}
        >
          {icon}
        </button>
      </Tooltip>
    );
  },
);
