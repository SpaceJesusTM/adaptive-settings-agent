import { useEffect, type ReactNode } from "react";
import type { GameId } from "./api/types";
import { AdaptiveWorkspace } from "./adaptive/AdaptiveWorkspace";
import { AssistantPanel } from "./adaptive/AssistantPanel";
import { StandaloneWorkspace } from "./adaptive/StandaloneWorkspace";
import { HistoryDrawer, Toasts } from "./components/chrome/HistoryDrawer";
import { StudyBar } from "./components/chrome/StudyBar";
import { useGameView } from "./components/settings/useGameView";
import { Cs2Menu } from "./games/cs2/Cs2Menu";
import { ValorantMenu } from "./games/valorant/ValorantMenu";
import { AttemptFlow, StudyLanding } from "./study/StudyFlow";
import { isStudyAttempt, studyLink, workspaceId } from "./study/location";
import { useAppStore } from "./store/useAppStore";
import { sessionAdaptive } from "./store/features";

function GameSurface({ game }: { game: GameId }) {
  const view = useGameView(game);
  if (!view.catalog || !view.state) return <div className="game-surface loading">Loading settings…</div>;
  return (
    <section className={`game-surface surface-${game}`} aria-label={`${view.catalog.displayName} settings (simulated)`}>
      {game === "valorant" ? (
        <ValorantMenu view={view} />
      ) : (
        <Cs2Menu view={view} onOpenSearch={() => document.getElementById("global-search")?.focus()} />
      )}
      <div className="surface-watermark" aria-hidden>
        Unofficial academic simulation · {view.catalog.shortName} catalogue {view.catalog.catalogVersion}
      </div>
    </section>
  );
}

function Platform({ taskCard, initialize = true }: { taskCard?: ReactNode; initialize?: boolean }) {
  const ready = useAppStore((s) => s.ready);
  const fatal = useAppStore((s) => s.fatal);
  const session = useAppStore((s) => s.session);
  const detachedWorkspaceActive = useAppStore((s) => s.detachedWorkspaceActive);
  const init = useAppStore((s) => s.init);

  useEffect(() => {
    if (initialize) void init();
  }, [initialize, init]);

  if (fatal) {
    return (
      <div className="fatal" role="alert">
        <h1>Cannot start the prototype</h1>
        <p>{fatal}</p>
        <p>Start the backend first (see README: <code>python scripts/dev.py</code>), then reload this page.</p>
      </div>
    );
  }
  if (!ready || !session) return <div className="boot">Loading the simulated settings…</div>;

  const isDetachedWorkspace = typeof window !== "undefined" && new URLSearchParams(window.location.search).get("view") === "workspace";
  if (isDetachedWorkspace) {
    return (
      <div className="detached-platform">
        {taskCard}
        <StandaloneWorkspace />
        <HistoryDrawer />
        <Toasts />
      </div>
    );
  }

  const game = session.selectedGame;
  const adaptive = sessionAdaptive(session);
  const showDockedAdaptive = adaptive && !detachedWorkspaceActive;
  return (
    <div className={`app game-${game} ${adaptive ? "cond-adaptive" : "cond-baseline"}`} data-game={game}>
      <div className="app-chrome">
        <StudyBar />
        {taskCard}
        {!taskCard && workspaceId()?.startsWith("free:") ? (
          <div className="task-card"><a href={studyLink(workspaceId()?.slice(5))}>Back to study tasks</a></div>
        ) : null}
      </div>
      <main className="workspace">
        <GameSurface game={game} />
        {showDockedAdaptive ? <AssistantPanel game={game} /> : null}
      </main>
      {showDockedAdaptive ? <AdaptiveWorkspace game={game} mode="docked" /> : null}
      <HistoryDrawer />
      <Toasts />
    </div>
  );
}


export function App() {
  const query = new URLSearchParams(window.location.search);
  const attempt = workspaceId();
  if (isStudyAttempt() && attempt) return (
    <AttemptFlow attemptId={attempt} renderPlatform={(taskCard) => <Platform initialize={false} taskCard={taskCard} />} />
  );
  if (attempt || query.get("view") === "workspace" || query.get("mode") === "developer") return <Platform />;
  return <StudyLanding studyId={query.get("study") ?? undefined} />;
}
