import type { RelevantCard } from "../api/types";

export function isActiveDiscoverCard(card: RelevantCard) {
  return card.state === "suggested" || card.state === "changed";
}
