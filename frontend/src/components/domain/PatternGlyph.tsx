export interface PatternGlyphProps {
  patternType: string;
}

export function PatternGlyph({ patternType }: PatternGlyphProps) {
  const norm = patternType.trim().toUpperCase().replace(/_/g, "-");

  if (norm === "FAN-IN") {
    return (
      <svg width="24" height="24" viewBox="0 0 24 24" aria-hidden="true" className="shrink-0 text-accent">
        <line x1="5" y1="5" x2="18" y2="12" stroke="currentColor" strokeWidth="1.5" />
        <line x1="5" y1="12" x2="18" y2="12" stroke="currentColor" strokeWidth="1.5" />
        <line x1="5" y1="19" x2="18" y2="12" stroke="currentColor" strokeWidth="1.5" />
        <circle cx="5" cy="5" r="2" fill="currentColor" />
        <circle cx="5" cy="12" r="2" fill="currentColor" />
        <circle cx="5" cy="19" r="2" fill="currentColor" />
        <circle cx="19" cy="12" r="2.5" fill="currentColor" />
      </svg>
    );
  }
  if (norm === "FAN-OUT") {
    return (
      <svg width="24" height="24" viewBox="0 0 24 24" aria-hidden="true" className="shrink-0 text-accent">
        <line x1="5" y1="12" x2="19" y2="5" stroke="currentColor" strokeWidth="1.5" />
        <line x1="5" y1="12" x2="19" y2="12" stroke="currentColor" strokeWidth="1.5" />
        <line x1="5" y1="12" x2="19" y2="19" stroke="currentColor" strokeWidth="1.5" />
        <circle cx="5" cy="12" r="2.5" fill="currentColor" />
        <circle cx="19" cy="5" r="2" fill="currentColor" />
        <circle cx="19" cy="12" r="2" fill="currentColor" />
        <circle cx="19" cy="19" r="2" fill="currentColor" />
      </svg>
    );
  }
  if (norm === "CYCLE") {
    return (
      <svg width="24" height="24" viewBox="0 0 24 24" aria-hidden="true" className="shrink-0 text-accent">
        <polygon points="12,4 20,18 4,18" fill="none" stroke="currentColor" strokeWidth="1.5" />
        <circle cx="12" cy="4" r="2.2" fill="currentColor" />
        <circle cx="20" cy="18" r="2.2" fill="currentColor" />
        <circle cx="4" cy="18" r="2.2" fill="currentColor" />
      </svg>
    );
  }
  if (norm === "SCATTER-GATHER" || norm === "GATHER-SCATTER") {
    return (
      <svg width="24" height="24" viewBox="0 0 24 24" aria-hidden="true" className="shrink-0 text-accent">
        <line x1="4" y1="12" x2="12" y2="5" stroke="currentColor" strokeWidth="1.4" />
        <line x1="4" y1="12" x2="12" y2="19" stroke="currentColor" strokeWidth="1.4" />
        <line x1="12" y1="5" x2="20" y2="12" stroke="currentColor" strokeWidth="1.4" />
        <line x1="12" y1="19" x2="20" y2="12" stroke="currentColor" strokeWidth="1.4" />
        <circle cx="4" cy="12" r="2" fill="currentColor" />
        <circle cx="12" cy="5" r="2" fill="currentColor" />
        <circle cx="12" cy="19" r="2" fill="currentColor" />
        <circle cx="20" cy="12" r="2" fill="currentColor" />
      </svg>
    );
  }
  if (norm === "BIPARTITE" || norm === "STACK") {
    return (
      <svg width="24" height="24" viewBox="0 0 24 24" aria-hidden="true" className="shrink-0 text-accent">
        <line x1="5" y1="6" x2="19" y2="6" stroke="currentColor" strokeWidth="1.4" />
        <line x1="5" y1="6" x2="19" y2="18" stroke="currentColor" strokeWidth="1.4" />
        <line x1="5" y1="18" x2="19" y2="6" stroke="currentColor" strokeWidth="1.4" />
        <line x1="5" y1="18" x2="19" y2="18" stroke="currentColor" strokeWidth="1.4" />
        <circle cx="5" cy="6" r="2" fill="currentColor" />
        <circle cx="5" cy="18" r="2" fill="currentColor" />
        <circle cx="19" cy="6" r="2" fill="currentColor" />
        <circle cx="19" cy="18" r="2" fill="currentColor" />
      </svg>
    );
  }
  if (norm === "STRUCTURING") {
    return (
      <svg width="24" height="24" viewBox="0 0 24 24" aria-hidden="true" className="shrink-0 text-accent">
        <line x1="4" y1="7" x2="20" y2="7" stroke="currentColor" strokeWidth="1.5" strokeDasharray="3 2" />
        <rect x="4" y="11" width="4" height="7" fill="currentColor" />
        <rect x="10" y="11" width="4" height="7" fill="currentColor" />
        <rect x="16" y="11" width="4" height="7" fill="currentColor" />
      </svg>
    );
  }
  // PASS-THROUGH, CHAIN, LINKED-COMPONENT default node-edge motif
  return (
    <svg width="24" height="24" viewBox="0 0 24 24" aria-hidden="true" className="shrink-0 text-accent">
      <line x1="4" y1="12" x2="20" y2="12" stroke="currentColor" strokeWidth="1.5" />
      <circle cx="4" cy="12" r="2.2" fill="currentColor" />
      <circle cx="12" cy="12" r="2.2" fill="currentColor" />
      <circle cx="20" cy="12" r="2.2" fill="currentColor" />
    </svg>
  );
}
