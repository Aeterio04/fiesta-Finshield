import { useSearchParams } from "react-router-dom";

export interface TabItem {
  id: string;
  label: string;
  count?: number;
}

export interface TabsProps {
  items: readonly TabItem[];
  value?: string;
  onChange?: (id: string) => void;
  urlParam?: string;
  ariaLabel: string;
}

export function Tabs({
  items,
  value,
  onChange,
  urlParam = "tab",
  ariaLabel,
}: TabsProps) {
  const [searchParams, setSearchParams] = useSearchParams();
  const paramVal = searchParams.get(urlParam);
  const firstId = items[0]?.id ?? "";
  const activeId =
    value ?? (paramVal && items.some((i) => i.id === paramVal) ? paramVal : firstId);

  const selectTab = (id: string) => {
    if (onChange) {
      onChange(id);
    } else {
      const next = new URLSearchParams(searchParams);
      next.set(urlParam, id);
      setSearchParams(next, { replace: true });
    }
  };

  return (
    <div
      role="tablist"
      aria-label={ariaLabel}
      className="flex items-center gap-4 border-b border-line overflow-x-auto"
    >
      {items.map((item) => {
        const active = item.id === activeId;
        return (
          <button
            key={item.id}
            type="button"
            role="tab"
            aria-selected={active}
            onClick={() => selectTab(item.id)}
            className={[
              "relative inline-flex h-9 items-center gap-1.5 px-1 type-table font-medium whitespace-nowrap transition-colors duration-fast",
              active ? "text-ink" : "text-ink-muted hover:text-ink",
            ].join(" ")}
          >
            <span>{item.label}</span>
            {item.count !== undefined ? (
              <span className="rounded-full bg-surface-sunken px-1.5 type-meta tabular-nums text-ink-muted">
                {item.count}
              </span>
            ) : null}
            {active ? (
              <span
                aria-hidden="true"
                className="absolute inset-x-0 bottom-0 h-0.5 bg-accent"
              />
            ) : null}
          </button>
        );
      })}
    </div>
  );
}
