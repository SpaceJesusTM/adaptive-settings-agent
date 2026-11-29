import { useEffect, useRef, type ReactNode } from "react";
import type { GameId, RelevantCard } from "../api/types";
import { trackStudyEvent } from "../study/events";
import { workspaceId } from "../study/location";

export function DiscoverExposure({ card, game, revision, children }: {
  card: RelevantCard;
  game: GameId;
  revision?: string | null;
  children: ReactNode;
}) {
  const element = useRef<HTMLDivElement>(null);
  const renderedKey = useRef<string | undefined>(undefined);
  const viewedKey = useRef<string | undefined>(undefined);
  useEffect(() => {
    if (!workspaceId()) return;
    const ids = { settingId: card.settingId, correlationId: card.cardId };
    const key = JSON.stringify([revision, card.cardId, card.state, card.currentValue, card.targetValue, card.why]);
    const payload = {
      game, cardId: card.cardId, checkId: card.checkId, ruleId: card.ruleId, revision,
      kind: card.kind, path: card.path, currentValue: card.currentValue, targetValue: card.targetValue,
      why: card.why, basedOn: card.basedOn, triggerGroup: card.triggerGroup,
    };
    if (renderedKey.current !== key) {
      renderedKey.current = key;
      trackStudyEvent("discover_card_rendered", payload, ids);
    }
    if (!element.current || typeof IntersectionObserver === "undefined" || viewedKey.current === key) return;
    let visible = false;
    let timer: number | undefined;
    const update = () => {
      window.clearTimeout(timer);
      if (!visible || document.visibilityState !== "visible" || viewedKey.current === key) return;
      timer = window.setTimeout(() => {
        viewedKey.current = key;
        trackStudyEvent("discover_card_viewed", { ...payload, minimumVisibleMs: 1000 }, ids);
      }, 1000);
    };
    const observer = new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting && entry.intersectionRatio > 0;
      update();
    });
    observer.observe(element.current);
    document.addEventListener("visibilitychange", update);
    return () => {
      observer.disconnect();
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", update);
    };
  }, [card, game, revision]);
  return <div className="rn-card-wrap" ref={element}>{children}</div>;
}
