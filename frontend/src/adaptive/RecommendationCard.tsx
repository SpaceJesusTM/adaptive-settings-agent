import { useState, type ReactNode } from "react";
import { descriptionSourceLabel, verificationLabel } from "../lib/format";

export type CardState =
  | "suggested"
  | "staged"
  | "applied"
  | "checked"
  | "no_longer_relevant"
  | "dismissed"
  | "rejected"
  | "locked"
  | "changed"
  | "stale"
  | "undone";

const STATE_LABEL: Record<CardState, string> = {
  suggested: "Suggested",
  staged: "Ready for review",
  applied: "Applied ✓",
  checked: "Checked",
  no_longer_relevant: "No longer relevant",
  dismissed: "Dismissed",
  rejected: "Rejected",
  locked: "Locked by you",
  changed: "Setting changed since",
  stale: "No longer available",
  undone: "Undone",
};

export interface CardModel {
  key: string;
  kind?: "change" | "inspect";
  triggerLabel?: string;
  label: string;
  path: string;
  from: string;
  to: string;
  whatItDoes: string;
  whatItDoesSource: string;
  why: string;
  whyOrigin: string;
  tradeoff: string | null;
  basedOn: string[];
  crossGame: boolean;
  dimensionLabel: string | null;
  verificationStatus: string;
  sourceURL: string;
  provenance: "ai" | "fallback" | "rules";
  state: CardState;
}

export function RecommendationCard({
  card,
  open,
  onToggle,
  onShow,
  onStage,
  onMarkChecked,
  onDismiss,
  onExplain,
  diagnostics = false,
  extraActions,
}: {
  card: CardModel;
  open?: boolean;
  onToggle?: (open: boolean) => void;
  onShow: () => void;
  onStage?: () => void;
  onMarkChecked?: () => void;
  onDismiss?: () => void;
  onExplain?: (open: boolean) => void;
  diagnostics?: boolean;
  extraActions?: ReactNode;
}) {
  const [localOpen, setLocalOpen] = useState(false);
  const expanded = open ?? localOpen;
  const toggle = () => (onToggle ? onToggle(!expanded) : setLocalOpen(!expanded));
  const [showWhy, setShowWhy] = useState(false);
  const reason = card.why.toLowerCase();
  const evidence = [...new Set(card.basedOn)].filter((basis) => basis.trim() && !reason.includes(basis.toLowerCase()));
  const inlineBasis = evidence.slice(0, 2);
  const additionalBasis = evidence.slice(2);
  const whyExtras = Boolean(card.dimensionLabel) || additionalBasis.length > 0 || (diagnostics && Boolean(card.whyOrigin));
  const resolved = card.state !== "suggested" && card.state !== "changed";
  const inspectOnly = card.kind === "inspect";
  const stateLabel =
    card.state === "checked"
      ? "Checked"
      : card.state === "applied"
        ? inspectOnly
          ? "Checked"
          : "Applied ✓"
        : inspectOnly && card.state === "suggested"
          ? "Manual review"
          : STATE_LABEL[card.state];

  return (
    <article className={`rec-card prov-${card.provenance} state-${card.state}`} aria-label={`Suggestion: ${card.label}`}>
      <header className="rec-head">
        <span className={`prov-badge prov-${card.provenance}`}>
          {card.triggerLabel ?? (card.provenance === "ai" ? "Local AI" : card.provenance === "fallback" ? "Offline fallback · not AI" : "Proactive check")}
        </span>
        <span className={`state-badge st-${card.state}`}>{stateLabel}</span>
      </header>
      <div className="rec-title">
        <strong>{card.label}</strong>
        <span className="rec-path">{card.path}</span>
      </div>
      {inspectOnly ? (
        <div className="rec-change" aria-label={`Current value ${card.from}`}>
          <span className="rec-from">Current: {card.from}</span>
          <span className="chip">Manual control</span>
        </div>
      ) : (
        <div className="rec-change" aria-label={`Change from ${card.from} to ${card.to}`}>
          <span className="rec-from">{card.from}</span>
          <span className="rec-arrow" aria-hidden>→</span>
          <span className="rec-to">{card.to}</span>
        </div>
      )}
      <div className="rec-why">
        <span className="layer-label">
          Why suggested now {diagnostics && card.whyOrigin ? <span className="rec-origin-chip">{card.whyOrigin}</span> : null}
        </span>
        <p>{card.why}</p>
        {inlineBasis.length ? <p className="rec-basis">Based on {inlineBasis.join("; ")}</p> : null}
      </div>
      <button type="button" className="rec-more" aria-expanded={expanded} onClick={toggle}>
        {expanded ? "Hide details" : "Details"}
      </button>
      {expanded ? (
        <div className="rec-layers">
          <div className="layer">
            <span className="layer-label">What this setting does {diagnostics ? <small>(from {descriptionSourceLabel(card.whatItDoesSource)})</small> : null}</span>
            <p>{card.whatItDoes}</p>
          </div>
          {card.tradeoff ? (
            <div className="layer">
              <span className="layer-label">Trade-offs &amp; caveats</span>
              <p>{card.tradeoff}</p>
            </div>
          ) : null}
          <p className="layer-source">
            {diagnostics ? `${verificationLabel(card.verificationStatus)} · ` : ""}
            <a href={card.sourceURL} target="_blank" rel="noreferrer noopener">source</a>
          </p>
        </div>
      ) : null}
      {showWhy ? (
        <div className="rec-evidence" role="note">
          <span className="layer-label">Why this appeared</span>
          <ul>
            {card.dimensionLabel ? <li>Focus: <strong>{card.dimensionLabel}</strong></li> : null}
            {additionalBasis.map((basis) => <li key={basis}>{basis}</li>)}
            {diagnostics && card.whyOrigin ? <li>Origin: {card.whyOrigin}</li> : null}
          </ul>
        </div>
      ) : null}
      <footer className="rec-actions">
        <button type="button" className="btn btn-small" onClick={onShow} title="Highlight this setting in its normal place in the menu">Show in settings</button>
        {!inspectOnly && onStage && !resolved ? (
          <button type="button" className="btn btn-small btn-primary" onClick={onStage}>Prepare for review</button>
        ) : null}
        {inspectOnly && onMarkChecked && !resolved ? (
          <button type="button" className="btn btn-small btn-primary" onClick={onMarkChecked}>Mark checked</button>
        ) : null}
        {whyExtras ? <button type="button" className="btn btn-small btn-ghost" aria-expanded={showWhy} onClick={() => { onExplain?.(!showWhy); setShowWhy(!showWhy); }}>Why this?</button> : null}
        {extraActions}
        {onDismiss && !resolved ? <button type="button" className="btn btn-small btn-ghost" onClick={onDismiss}>Dismiss</button> : null}
      </footer>
    </article>
  );
}
