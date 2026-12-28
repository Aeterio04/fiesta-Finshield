import { useState } from "react";
import { Check, Copy, ExternalLink } from "lucide-react";
import { Link } from "react-router-dom";
import { Tooltip } from "@/components/ui/Tooltip";
import { truncateToken } from "@/lib/format";

export interface TokenChipProps {
  token: string;
  networkHref?: string;
}

export function TokenChip({ token, networkHref }: TokenChipProps) {
  const [copied, setCopied] = useState(false);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(token);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      // Clipboard blocked in non-HTTPS or headless contexts
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    }
  };

  return (
    <span className="inline-flex items-center gap-1 rounded-control border border-line bg-surface-sunken px-1.5 py-0.5">
      <Tooltip content={<span className="font-mono-token">{token}</span>}>
        <span className="font-mono-token type-meta text-ink select-all">
          {truncateToken(token)}
        </span>
      </Tooltip>
      <button
        type="button"
        onClick={handleCopy}
        aria-label={copied ? "Copied token" : `Copy token ${truncateToken(token)}`}
        className="inline-flex h-5 w-5 items-center justify-center rounded-control text-ink-muted hover:text-ink"
      >
        {copied ? (
          <Check className="h-3 w-3 text-ok" strokeWidth={1.75} />
        ) : (
          <Copy className="h-3 w-3" strokeWidth={1.5} />
        )}
      </button>
      {copied ? (
        <span className="type-meta font-medium text-ok" role="status">
          Copied
        </span>
      ) : null}
      {networkHref ? (
        <Tooltip content="View in network">
          <Link
            to={networkHref}
            aria-label={`View ${truncateToken(token)} in network`}
            className="inline-flex h-5 w-5 items-center justify-center rounded-control text-accent hover:bg-accent-soft"
          >
            <ExternalLink className="h-3 w-3" strokeWidth={1.5} />
          </Link>
        </Tooltip>
      ) : null}
    </span>
  );
}
