import { useEffect, useState } from "react";
import type { HistoryBatch } from "../../api/types";
import { gameName, timeAgo } from "../../lib/format";
import { useAppStore } from "../../store/useAppStore";
import { sessionHistory } from "../../store/features";
import { trackStudyEvent } from "../../study/events";

function batchTitle(batch: HistoryBatch) {
  const proposed = batch.originalProposalCount;
  if (proposed === undefined) return batch.label;
  const title = batch.label?.replace(/\s*\(\d+(?: changes| applied)?\)$/, "");
  return `${title ? title + " · " : ""}${proposed} proposed · ${batch.appliedCount ?? batch.events.length} applied`;
}

export function HistoryDrawer() {
  const open = useAppStore((s) => s.historyOpen);
  const setOpen = useAppStore((s) => s.setHistoryOpen);
  const game = useAppStore((s) => s.session?.selectedGame);
  const adaptive = useAppStore((s) => sessionHistory(s.session));
  const experimenter = useAppStore((s) => s.experimenterMode);
  const history = useAppStore((s) => (game ? s.history[game] : undefined));
  const undo = useAppStore((s) => s.undo);
  const restageHistoryBatch = useAppStore((s) => s.restageHistoryBatch);
  const requestFocusInMainWindow = useAppStore((s) => s.requestFocusInMainWindow);
  const [expandedWhy, setExpandedWhy] = useState<Record<string, boolean>>({});

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, setOpen]);

  if (!open || !game || (!adaptive && !experimenter)) return null;
  return (
    <div className="drawer-scrim" onMouseDown={(e) => e.target === e.currentTarget && setOpen(false)}>
      <aside className="drawer" role="dialog" aria-label={`${gameName(game)} change history`}>
        <header className="drawer-head">
          <div>
            <strong>Change history · {gameName(game)}</strong>
            <small>
              What changed and why. Undo a change or restage it as a draft — nothing applies until you confirm.
            </small>
          </div>
          <button type="button" className="sc-close" aria-label="Close history" onClick={() => setOpen(false)}>
            ×
          </button>
        </header>
        <ol className="history-list">
          {(history ?? []).length === 0 ? <li className="history-empty">No history yet in this game.</li> : null}
          {(history ?? []).map((b) => {
            const prov = b.provenance;
            const hasRationale = Boolean(prov?.hasRecordedRationale);
            const showWhy = Boolean(expandedWhy[b.batchId]);
            const hasEventWhy = b.events.some((e) => e.why || e.tradeoff || e.basedOn);
            return (
              <li
                key={b.batchId}
                className={`history-item src-${b.source} ${b.undoneByBatchId ? "is-undone" : ""} ${b.superseded ? "is-superseded" : ""}`}
              >
                <div className="history-meta">
                  <span className={`badge badge-${b.source}`}>{b.sourceLabel}</span>
                  <time dateTime={b.createdAt} title={new Date(b.createdAt).toLocaleString()}>
                    {timeAgo(b.createdAt)}
                  </time>
                  {b.entryType === "discover_inspection" ? null : b.undoneByBatchId ? (
                    <span className="badge badge-undone">Undone</span>
                  ) : b.superseded ? (
                    <span className="badge badge-superseded">Changed since</span>
                  ) : (
                    <span className="badge badge-current">Active</span>
                  )}
                  {prov?.restagedFromBatchId ? <span className="badge">Restaged</span> : null}
                  {b.outdatedForCurrentGoal ? (
                    <span className="badge badge-warn">Outdated for current goal</span>
                  ) : null}
                </div>

                {batchTitle(b) ? <div className="history-label">{batchTitle(b)}</div> : null}

                {b.discoverCard ? (
                  <details className="history-review" onToggle={(e) => {
                    if (!(e.currentTarget as HTMLDetailsElement).open) return;
                    trackStudyEvent("history_entry_reviewed", {
                      game, batchId: b.batchId, entryType: b.entryType ?? "change_batch", cardId: b.discoverCard?.cardId,
                      action: b.entryType === "discover_inspection" ? "revisit" : "review",
                    }, { settingId: b.discoverCard?.settingId, correlationId: b.batchId });
                  }}>
                    <summary>{b.entryType === "discover_inspection" ? "Review / Revisit" : "Review original Discover card"}</summary>
                    <p>{b.discoverCard.path}</p>
                    <p>{b.entryType === "discover_inspection" ? "At inspection" : "When suggested"} · {b.discoverCard.inspectedDisplay ?? b.discoverCard.currentDisplay}</p>
                    {b.entryType === "discover_inspection" ? <p>Current value · {b.discoverCard.liveDisplay ?? "Unavailable"}</p> : <p>Suggested value · {b.discoverCard.targetDisplay}</p>}
                    <p>{b.discoverCard.why}</p>
                    {b.discoverCard.whatItDoes ? <p>{b.discoverCard.whatItDoes}</p> : null}
                    {b.discoverCard.basedOn?.length ? <ul>{b.discoverCard.basedOn.map((evidence) => <li key={evidence}>{evidence}</li>)}</ul> : null}
                    {b.entryType === "discover_inspection" ? <button type="button" className="btn btn-small" onClick={() => {
                      trackStudyEvent("history_entry_show_in_settings", { game, batchId: b.batchId, cardId: b.discoverCard!.cardId },
                        { settingId: b.discoverCard!.settingId, correlationId: b.batchId });
                      setOpen(false);
                      requestFocusInMainWindow(game, b.discoverCard!.settingId, "history");
                    }}>Show in settings</button> : null}
                  </details>
                ) : null}

                {prov?.userRequest ? (
                  <p className="history-request">
                    <strong>{prov.userRequestIsExcerpt ? "Request excerpt:" : "Original request:"}</strong> “{prov.userRequest}”
                  </p>
                ) : hasRationale && prov?.planReason ? (
                  <p className="history-request">{prov.planReason}</p>
                ) : b.discoverCard ? null : (
                  <p className="history-missing-prov">
                    Manual edit — no assistant rationale was recorded.
                  </p>
                )}

                <ul className="history-events">
                  {b.events.map((e) => (
                    <li key={e.eventId}>
                      <button
                        type="button"
                        className="link"
                        onClick={() => {
                          setOpen(false);
                          requestFocusInMainWindow(game, e.settingId, "history");
                        }}
                      >
                        {e.label}
                      </button>
                      : <span className="old">{e.oldDisplay}</span> → <span className="new">{e.newDisplay}</span>
                      {!e.stillCurrent && e.currentDisplay ? (
                        <span className="history-now"> (now {e.currentDisplay})</span>
                      ) : null}
                      {e.wasEditedByUser ? <span className="chip">edited before apply</span> : null}
                      <span className="history-path">{e.path}</span>
                    </li>
                  ))}
                </ul>

                {hasRationale && hasEventWhy ? (
                  <div className="history-why-wrap">
                    <button
                      type="button"
                      className="link"
                      aria-expanded={showWhy}
                      onClick={() => setExpandedWhy((m) => ({ ...m, [b.batchId]: !m[b.batchId] }))}
                    >
                      {showWhy ? "Hide original reasoning & trade-offs" : "Why suggested & trade-offs"}
                    </button>
                    {showWhy ? (
                      <ul className="history-why-list">
                        {b.events.map((e) =>
                          e.why || e.tradeoff || e.basedOn ? (
                            <li key={e.eventId}>
                              <strong>{e.label}:</strong> {e.why ?? e.basedOn}
                              {e.tradeoff ? <span className="history-tradeoff"> Trade-off: {e.tradeoff}</span> : null}
                            </li>
                          ) : null,
                        )}
                      </ul>
                    ) : null}
                  </div>
                ) : null}

                {b.entryType !== "discover_inspection" ? <div className="history-actions">
                  {b.undoable ? (
                    <button type="button" className="btn btn-small" onClick={() => {
                      trackStudyEvent("history_undo_clicked", { game, batchId: b.batchId, source: b.source }, { correlationId: b.batchId });
                      void undo(b);
                    }}>
                      Undo
                    </button>
                  ) : !b.undoneByBatchId ? (
                    <span className="history-note" title="A later change touched the same setting; undo that one first.">
                      Undo unavailable (changed later)
                    </span>
                  ) : null}

                  {adaptive && b.source !== "reset" ? (
                    <button
                      type="button"
                      className="btn btn-small btn-ghost"
                      title="Open an editable draft with these target values in Changes (nothing changes until you apply)"
                      onClick={() => {
                        trackStudyEvent("history_restage_clicked", { game, batchId: b.batchId, source: b.source }, { correlationId: b.batchId });
                        void restageHistoryBatch(b);
                      }}
                    >
                      Review &amp; restage
                    </button>
                  ) : null}
                </div> : null}
              </li>
            );
          })}
        </ol>
      </aside>
    </div>
  );
}

export function Toasts() {
  const toasts = useAppStore((s) => s.toasts);
  const dismiss = useAppStore((s) => s.dismissToast);
  return (
    <div className="toasts" aria-live="polite" aria-atomic="false">
      {toasts.map((t) => (
        <div key={t.id} className={`toast toast-${t.kind}`} role={t.kind === "error" ? "alert" : "status"}>
          <span>{t.text}</span>
          <button type="button" aria-label="Dismiss notification" onClick={() => dismiss(t.id)}>
            ×
          </button>
        </div>
      ))}
    </div>
  );
}
