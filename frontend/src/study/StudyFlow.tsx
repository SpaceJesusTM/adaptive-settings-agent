import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { ApiError } from "../api/client";
import { broadcastSync, subscribeSync } from "../lib/sync";
import { gameName } from "../lib/format";
import { useAppStore } from "../store/useAppStore";
import { studyApi, type Attempt, type ProtocolTask, type Study, type FinishReason, type TaskStatus } from "./api";
import { drainStudyEvents, hasPendingStudyEvents, setStudyEventsEnabled } from "./events";
import { rememberedStudy, studyLink } from "./location";
import { statusLabel, StudyControls } from "./StudyControls";

function statusError(error: unknown) {
  return error instanceof Error ? error.message : String(error);
}

function isTerminalTask(status?: TaskStatus) {
  return status === "completed" || status === "timed_out" || status === "abandoned" || status === "unavailable";
}

export function StudyLanding({ studyId }: { studyId?: string }) {
  const [study, setStudy] = useState<Study>();
  const [tasks, setTasks] = useState<ProtocolTask[]>([]);
  const [participant, setParticipant] = useState("");
  const [busy, setBusy] = useState<string>();
  const [error, setError] = useState("");
  const experimenter = useAppStore((state) => state.experimenterMode);
  const setExperimenter = useAppStore((state) => state.setExperimenterMode);

  useEffect(() => {
    let cancelled = false;
    void Promise.all([studyApi.protocol(), studyId ? studyApi.get(studyId) : Promise.resolve(undefined)])
      .then(([protocol, selected]) => {
        if (cancelled) return;
        setTasks([...protocol.tasks].sort((a, b) => a.order - b.order));
        setStudy(selected);
        if (selected) rememberedStudy(selected.participantId, selected.studyId);
      })
      .catch((err) => { if (!cancelled) setError(statusError(err)); });
    return () => { cancelled = true; };
  }, [studyId]);

  const prepare = async (taskId: string) => {
    if (!study) return;
    setBusy(taskId);
    setError("");
    try {
      const attempt = await studyApi.prepare(study.studyId, taskId);
      window.location.assign(studyLink(study.studyId, { attempt: attempt.attemptId }));
    } catch (err) {
      setError(err instanceof ApiError && err.code === "dependency_missing"
        ? "This task needs experimenter help before it can start."
        : statusError(err));
      setBusy(undefined);
    }
  };

  const progressByTask = new Map(study?.tasks.map((task) => [task.taskId, task]));
  const nextTask = tasks.find((task) => !isTerminalTask(progressByTask.get(task.taskId)?.status));
  const complete = study?.tasks.filter((task) => isTerminalTask(task.status)).length ?? 0;

  return (
    <div className="study-page">
      <header className="study-page-bar">
        <span className="sb-logo" aria-hidden>◆</span> <strong>GamePlan</strong>
        <button className="btn btn-small" aria-pressed={experimenter} onClick={() => setExperimenter(!experimenter)}>Experimenter</button>
      </header>
      <main>
        <h1>Settings study</h1>
        {study ? (
          <>
            <p>Participant {study.participantId} · {complete} of {tasks.length} tasks finished</p>
            <a className="btn btn-small" href={studyLink()}>Change participant</a>
            <section className="study-free">
              <h2>Free Exploration</h2>
              <p>Explore the simulated settings at your own pace.</p>
              <a className="btn btn-primary" href={studyLink(study.studyId, { free: true })}>Open Free Exploration</a>
            </section>
            <ol className="study-task-list">
              {tasks.map((task) => {
                const progress = progressByTask.get(task.taskId);
                const status = progress?.status ?? "not_started";
                const resume = status === "prepared" || status === "in_progress";
                return (
                  <li key={task.taskId}>
                    <div><h2>{task.name}</h2><small>{gameName(task.game)} · {status === "not_started" && nextTask?.taskId !== task.taskId ? "Upcoming" : statusLabel[status]}</small></div>
                    {resume && nextTask?.taskId === task.taskId && progress?.currentAttemptId ? (
                      <a className="btn" href={studyLink(study.studyId, { attempt: progress.currentAttemptId })}>{status === "in_progress" ? "Resume" : "Read instructions"}</a>
                    ) : nextTask?.taskId === task.taskId && status === "not_started" ? (
                      <button className="btn" disabled={Boolean(busy)} onClick={() => void prepare(task.taskId)}>
                        {busy === task.taskId ? "Preparing…" : "Prepare"}
                      </button>
                    ) : null}
                  </li>
                );
              })}
            </ol>
          </>
        ) : (
          <form className="sc-row" onSubmit={(event) => {
            event.preventDefault();
            const selected = rememberedStudy(participant);
            if (selected) window.location.assign(studyLink(selected));
            else setError("Ask the experimenter to open your participant study on this device.");
          }}>
            <label>Participant ID <input value={participant} onChange={(event) => setParticipant(event.target.value)} placeholder="P01" required /></label>
            <button className="btn btn-primary">Continue</button>
          </form>
        )}
        {error ? <p role="alert">{error}</p> : null}
        {experimenter ? <>
          <StudyControls studyId={studyId} onUpdate={() => {
            if (!studyId) return;
            void studyApi.get(studyId).then((selected) => {
              setStudy(selected);
              setError("");
            }).catch((err) => setError(statusError(err)));
          }} />
          <p><a href="?mode=developer">Open developer simulator</a></p>
        </> : null}
      </main>
    </div>
  );
}

interface TimedAttempt extends Attempt {
  localDeadline: number;
}

function timed(attempt: Attempt): TimedAttempt {
  const clock = attempt.serverNow ? Date.parse(attempt.serverNow) : Date.now();
  return { ...attempt, localDeadline: attempt.deadlineAt ? Date.now() + (Date.parse(attempt.deadlineAt) - clock) : Infinity };
}

export function AttemptFlow({ attemptId, renderPlatform }: {
  attemptId: string;
  renderPlatform: (taskCard: ReactNode) => ReactNode;
}) {
  const [attempt, setAttempt] = useState<TimedAttempt>();
  const [error, setError] = useState("");
  const [now, setNow] = useState(Date.now);
  const [confirmation, setConfirmation] = useState(false);
  const [locked, setLocked] = useState(false);
  const [busy, setBusy] = useState(false);
  const mutating = useRef(false);
  const ready = useAppStore((state) => state.ready);
  const fatal = useAppStore((state) => state.fatal);
  const init = useAppStore((state) => state.init);
  const refreshAdaptive = useAppStore((state) => state.refreshAdaptive);
  const experimenter = useAppStore((state) => state.experimenterMode);
  const setExperimenter = useAppStore((state) => state.setExperimenterMode);

  useEffect(() => {
    let cancelled = false;
    let version = 0;
    const reload = async (ended = false) => {
      if (ended) setLocked(true);
      const current = ++version;
      try {
        const fresh = await studyApi.attempt(attemptId);
        if (!cancelled && current === version && !mutating.current) {
          setAttempt((previous) => previous?.startedAt && fresh.status === "prepared" ? previous : timed(fresh));
          setError("");
        }
      } catch (err) {
        if (!cancelled && current === version) setError(statusError(err));
      }
    };
    void reload();
    void studyApi.protocol().then((protocol) => {
      if (!cancelled) setProtocol(protocol.tasks);
    }).catch((err) => { if (!cancelled) setError(statusError(err)); });
    const onEnded = () => void reload(true);
    const onFocus = () => void reload();
    const poll = window.setInterval(onFocus, 5000);
    const unsubscribe = subscribeSync((message) => {
      if (message.type === "study_attempt_finished" && message.attemptId === attemptId) onEnded();
    });
    window.addEventListener("study-attempt-ended", onEnded);
    window.addEventListener("focus", onFocus);
    window.addEventListener("pageshow", onFocus);
    return () => {
      cancelled = true;
      unsubscribe();
      window.clearInterval(poll);
      window.removeEventListener("study-attempt-ended", onEnded);
      window.removeEventListener("focus", onFocus);
      window.removeEventListener("pageshow", onFocus);
    };
  }, [attemptId]);

  const [protocol, setProtocol] = useState<ProtocolTask[]>([]);
  const task = protocol.find((entry) => entry.taskId === attempt?.taskId);
  const available = attempt?.status === "prepared" || attempt?.status === "in_progress";
  useEffect(() => { if (available && !ready) void init(); }, [available, ready, init]);

  const act = async (reason?: FinishReason) => {
    if (mutating.current) return;
    mutating.current = true;
    setBusy(true);
    setError("");
    try {
      // Finish (declared, cap, abandoned) waits briefly for queued UI events so a last inspection is not dropped.
      if (reason) await drainStudyEvents();
      const state = reason ? await studyApi.finish(attemptId, reason) : await studyApi.start(attemptId);
      setAttempt(timed(state));
      if (!reason && state.status === "in_progress") useAppStore.getState().resetNavForStudyStart();
      if (reason && state.status !== "in_progress" && state.status !== "prepared") {
        broadcastSync({ type: "study_attempt_finished", attemptId });
      }
      setNow(Date.now());
      setConfirmation(false);
    } catch (err) {
      setError(statusError(err));
    } finally {
      mutating.current = false;
      setBusy(false);
    }
  };

  const timeCapsDisabled = attempt?.timeCapsEnforced === false;
  const runningDeadline = attempt?.status === "in_progress" && !timeCapsDisabled ? attempt.localDeadline : undefined;
  useEffect(() => {
    if (runningDeadline === undefined || !Number.isFinite(runningDeadline)) return;
    const updateNow = () => setNow(Date.now());
    updateNow();
    const tick = window.setInterval(updateNow, 1000);
    const timeout = window.setTimeout(updateNow, Math.max(0, runningDeadline - Date.now()));
    return () => {
      window.clearInterval(tick);
      window.clearTimeout(timeout);
    };
  }, [runningDeadline]);
  const expired = runningDeadline !== undefined && now >= runningDeadline;
  const capSent = useRef(false);
  useEffect(() => {
    if (expired && !busy && !locked && !capSent.current) {
      capSent.current = true;
      void act("cap");
    }
  }, [expired, busy, locked]);

  const ongoing = attempt?.status === "in_progress" && !locked && !expired;
  const studyId = attempt?.studyId;
  useEffect(() => {
    if (!studyId) return;
    const url = new URL(window.location.href);
    if (url.searchParams.get("study") === studyId) return;
    url.searchParams.set("study", studyId);
    window.history.replaceState(null, "", url);
  }, [studyId]);
  const game = attempt?.game;
  useEffect(() => {
    if (ongoing && game && ready) void refreshAdaptive(game).catch((err) => setError(statusError(err)));
  }, [ongoing, game, ready, refreshAdaptive]);
  useLayoutEffect(() => {
    setStudyEventsEnabled(ongoing);
    return () => setStudyEventsEnabled(false);
  }, [ongoing]);

  if (!attempt || !task || (attempt.status === "in_progress" && !ready && !locked && !expired)) return <main className="study-page"><p role={error || fatal ? "alert" : "status"}>{error || fatal || "Loading task…"}</p><a href={studyLink()}>Study home</a></main>;
  const ended = !available || locked || expired;
  if (ended || attempt.status === "prepared") {
    return (
      <div className="study-page">
        <header className="study-page-bar"><strong>GamePlan</strong> <button className="btn btn-small" aria-pressed={experimenter} onClick={() => setExperimenter(!experimenter)}>Experimenter</button></header>
        <main>
          <h1>{ended ? expired || attempt.status === "timed_out" ? "Time is up" : "Task finished" : task.name}</h1>
          {ended ? <p>Your settings for this task are locked.</p> : <>
            <p className="study-instructions">{task.instruction}</p>
            {!timeCapsDisabled ? <p>Time limit {task.capSeconds >= 60 ? `${Math.floor(task.capSeconds / 60)} min ` : ""}{task.capSeconds % 60 ? `${task.capSeconds % 60} sec` : ""}</p> : null}
            <button className="btn btn-primary" disabled={busy || !ready || !available} onClick={() => void act()}>{ready ? "Start task" : "Loading settings…"}</button>
          </>}
          {error || fatal ? <p role="alert">{error || fatal}</p> : null}
          {expired && error ? <button className="btn" disabled={busy} onClick={() => void act("cap")}>Retry finish</button> : null}
          <p><a href={studyLink(attempt.studyId)} onClick={(event) => {
            if (!hasPendingStudyEvents()) return;
            event.preventDefault();
            const href = event.currentTarget.href;
            void drainStudyEvents().finally(() => window.location.assign(href));
          }}>Back to study tasks</a></p>
          {experimenter ? <StudyControls studyId={attempt.studyId} attemptId={attempt.attemptId} onUpdate={() => {
            void studyApi.attempt(attemptId).then((fresh) => setAttempt(timed(fresh))).catch((err) => setError(statusError(err)));
          }} /> : null}
        </main>
      </div>
    );
  }

  const seconds = Math.max(0, Math.ceil(((runningDeadline ?? Infinity) - now) / 1000));
  return renderPlatform(
    <section className="task-card" aria-label="Current task">
      <details open>
        <summary>{task.name} · Instructions</summary>
        <p className="study-instructions">{task.instruction}</p>
      </details>
      <div className="task-actions">
        {Number.isFinite(seconds) ? <time aria-label="Time remaining">{Math.floor(seconds / 60)}:{String(seconds % 60).padStart(2, "0")}</time> : null}
        {experimenter && timeCapsDisabled ? <span>Time caps: disabled</span> : null}
        {confirmation ? <>
          <span>Finish this task?</span>
          <button className="btn btn-primary" disabled={busy} onClick={() => void act("declared")}>Confirm finish</button>
          <button className="btn" disabled={busy} onClick={() => setConfirmation(false)}>Keep working</button>
        </> : <button className="btn" onClick={() => setConfirmation(true)}>I&apos;m done</button>}
      </div>
      {error ? <p role="alert">{error}</p> : null}
    </section>
  );
}
