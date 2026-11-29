import { useEffect, useState } from "react";
import { studyApi, type DataKind, type FinishReason, type NoteKind, type ProtocolTask, type Study, type StudySummary } from "./api";
import { broadcastSync } from "../lib/sync";
import { useAppStore } from "../store/useAppStore";
import { rememberedStudy, studyLink, workspaceId } from "./location";

export const statusLabel = {
  not_started: "Ready to prepare",
  prepared: "Ready to start",
  in_progress: "In progress",
  completed: "Complete",
  timed_out: "Time is up",
  abandoned: "Ended",
  unavailable: "Unavailable",
};

function download(name: string, content: string, type: string) {
  const url = URL.createObjectURL(new Blob([content], { type }));
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function StudyControls({ studyId, attemptId, onUpdate }: {
  studyId?: string;
  attemptId?: string;
  onUpdate?: () => void;
}) {
  const setExperimenterMode = useAppStore((state) => state.setExperimenterMode);
  const [studies, setStudies] = useState<StudySummary[]>([]);
  const [study, setStudy] = useState<Study | null>(null);
  const [tasks, setTasks] = useState<ProtocolTask[]>([]);
  const [participant, setParticipant] = useState("");
  const [dataKind, setDataKind] = useState<DataKind>("participant");
  const [taskId, setTaskId] = useState("");
  const [selectedAttempt, setSelectedAttempt] = useState(attemptId ?? "");
  const [reason, setReason] = useState("");
  const [override, setOverride] = useState("");
  const [useDefaultSetup, setUseDefaultSetup] = useState(false);
  const [detail, setDetail] = useState<{ id: string; data: unknown } | null>(null);
  const [note, setNote] = useState("");
  const [kind, setKind] = useState<NoteKind>("note");
  const [instrument, setInstrument] = useState("pre-study");
  const [responses, setResponses] = useState("");
  const [table, setTable] = useState("attempts");
  const [error, setError] = useState("");
  const [saved, setSaved] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let cancelled = false;
    void Promise.all([studyApi.list(), studyApi.protocol(), studyId ? studyApi.get(studyId, true) : Promise.resolve(null)])
      .then(([list, protocol, selected]) => {
        if (cancelled) return;
        setStudies(list);
        setTasks([...protocol.tasks].sort((a, b) => a.order - b.order));
        setStudy(selected);
        const task = selected?.tasks.find((item) => item.attempts?.some((attempt) => attempt.attemptId === attemptId));
        setTaskId(task?.taskId ?? protocol.tasks[0]?.taskId ?? "");
      })
      .catch((err: Error) => { if (!cancelled) setError(err.message); });
    return () => { cancelled = true; };
  }, [studyId, attemptId]);

  const run = async (action: () => Promise<void>) => {
    setBusy(true);
    setError("");
    setSaved("");
    try {
      await action();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const task = study?.tasks.find((item) => item.taskId === taskId);
  const attempt = task?.attempts?.find((item) => item.attemptId === (selectedAttempt || task.currentAttemptId));
  const active = attempt?.status === "prepared" || attempt?.status === "in_progress";
  const hasPrerequisite = tasks.some((entry) => entry.taskId === taskId && entry.order > 1);
  const canMarkUnavailable = hasPrerequisite && (task?.status === "not_started" || task?.status === "abandoned");
  const retry = Boolean(task?.attempts?.length) || task?.status === "unavailable";
  const clearSetup = () => {
    setReason("");
    setOverride("");
    setUseDefaultSetup(false);
  };
  const association = { taskId: taskId || undefined, attemptId: attempt?.attemptId };
  const finish = (finishReason: FinishReason) => {
    if (!study || !attempt) return;
    void run(async () => {
      await studyApi.finish(attempt.attemptId, finishReason, true);
      if (workspaceId() === attempt.attemptId) {
        window.dispatchEvent(new Event("study-attempt-ended"));
        broadcastSync({ type: "study_attempt_finished", attemptId: attempt.attemptId });
      }
      setStudy(await studyApi.get(study.studyId, true));
      setDetail(null);
      onUpdate?.();
    });
  };

  return (
    <section className="study-admin" aria-label="Participant study">
      <fieldset disabled={busy}>
        <legend>Participant study</legend>
        <form className="sc-row" onSubmit={(event) => {
          event.preventDefault();
          void run(async () => {
            const created = await studyApi.create(participant.trim(), dataKind);
            setStudy(created);
            rememberedStudy(created.participantId, created.studyId);
            setStudies(await studyApi.list());
            setSelectedAttempt("");
            clearSetup();
            setParticipant("");
            setDataKind("participant");
          });
        }}>
          <label>Participant ID <input value={participant} onChange={(event) => setParticipant(event.target.value)} placeholder="P01" required /></label>
          <label>Data kind (recorded in every export row) <select value={dataKind} required onChange={(event) => setDataKind(event.target.value as DataKind)}>
            <option value="participant">Real participant</option>
            <option value="simulated_rehearsal">Simulated rehearsal (not a participant)</option>
            <option value="developer">Developer / testing</option>
          </select></label>
          <button className="btn" disabled={!participant.trim()}>Create participant</button>
        </form>
        <div className="sc-row">
          <label>Select participant <select value={study?.studyId ?? ""} onChange={(event) => {
            const selected = event.target.value;
            setDetail(null);
            setSelectedAttempt("");
            clearSetup();
            void run(async () => {
              const selectedStudy = selected ? await studyApi.get(selected, true) : null;
              setStudy(selectedStudy);
              if (selectedStudy) rememberedStudy(selectedStudy.participantId, selectedStudy.studyId);
            });
          }}>
            <option value="">Select…</option>
            {studies.map((item) => <option key={item.studyId} value={item.studyId}>{item.participantId}{item.dataKind && item.dataKind !== "participant" ? ` (${item.dataKind})` : ""}</option>)}
          </select></label>
          {study ? <a className="btn" href={studyLink(study.studyId)} onClick={() => setExperimenterMode(false)}>Open participant tasks</a> : null}
        </div>
      </fieldset>
      {study ? (
        <>
          <fieldset disabled={busy}>
            <legend>Task attempts</legend>
            {study.timeCapsEnforced === false ? <p>Time caps: disabled</p> : null}
            <label>Task <select aria-label="Task" value={taskId} onChange={(event) => {
              setTaskId(event.target.value);
              clearSetup();
              setSelectedAttempt("");
              setDetail(null);
            }}>
              <option value="">Study-wide</option>
              {tasks.map((item) => <option key={item.taskId} value={item.taskId}>{item.taskId} · {item.name} · {statusLabel[study.tasks.find((entry) => entry.taskId === item.taskId)?.status ?? "not_started"]}</option>)}
            </select></label>
            {task ? (
              <>
                <label>Attempt <select value={selectedAttempt || task.currentAttemptId || ""} onChange={(event) => {
                  setSelectedAttempt(event.target.value);
                  setDetail(null);
                }}>
                  <option value="" disabled>No attempt</option>
                  {task.attempts?.map((item, index) => <option key={item.attemptId} value={item.attemptId}>{index + 1} · {statusLabel[item.status]}</option>)}
                </select></label>
                {attempt ? <div className="sc-row">
                  <a className="btn" href={studyLink(study.studyId, { attempt: attempt.attemptId })}>Open attempt</a>
                  <button type="button" className="btn" onClick={() => void run(async () =>
                    setDetail({ id: attempt.attemptId, data: await studyApi.detail(attempt.attemptId) }))}>View attempt detail and scores</button>
                  {active ? <button type="button" className="btn" onClick={() => finish("abandoned")}>Abandon attempt</button> : null}
                  {attempt.status === "in_progress" ? <button type="button" className="btn" onClick={() => finish("experimenter_stop")}>Stop attempt</button> : null}
                </div> : null}
                <form className="sc-row" onSubmit={(event) => {
                  event.preventDefault();
                  void run(async () => {
                    const prepared = await studyApi.prepare(study.studyId, taskId, {
                      reason: reason.trim() || undefined,
                      sourceAttemptOverride: useDefaultSetup ? true : override.trim() || undefined,
                    }, true);
                    setStudy(await studyApi.get(study.studyId, true));
                    setSelectedAttempt(prepared.attemptId);
                    clearSetup();
                    setDetail(null);
                    onUpdate?.();
                  });
                }}>
                  <label>Setup or retry reason <input value={reason} onChange={(event) => setReason(event.target.value)} required={retry || useDefaultSetup || Boolean(override.trim())} /></label>
                  {hasPrerequisite ? <>
                    <label>Source attempt override <input value={override} disabled={useDefaultSetup} placeholder="Completed attempt ID" onChange={(event) => setOverride(event.target.value)} /></label>
                    <label><input type="checkbox" checked={useDefaultSetup} onChange={(event) => setUseDefaultSetup(event.target.checked)} /> Use documented default setup</label>
                  </> : null}
                  <button className="btn" disabled={task.status === "prepared" || task.status === "in_progress"}>{retry ? "Prepare retry" : "Prepare task"}</button>
                  {canMarkUnavailable ? <button type="button" className="btn" disabled={!reason.trim()} onClick={() => void run(async () => {
                    await studyApi.unavailable(study.studyId, taskId, reason.trim());
                    clearSetup();
                    setStudy(await studyApi.get(study.studyId, true));
                    setSaved("Task marked unavailable.");
                    onUpdate?.();
                  })}>Mark task unavailable</button> : null}
                </form>
                {detail && detail.id === attempt?.attemptId ? <pre className="study-detail">{JSON.stringify(detail.data, null, 2)}</pre> : null}
              </>
            ) : null}
          </fieldset>
          <fieldset disabled={busy}>
            <legend>Notes and assessments</legend>
            <form className="sc-row" onSubmit={(event) => {
              event.preventDefault();
              void run(async () => {
                await studyApi.note(study.studyId, { ...association, kind, text: note.trim() });
                setSaved("Note saved.");
                setNote("");
              });
            }}>
              <label>Note type <select value={kind} onChange={(event) => setKind(event.target.value as NoteKind)}>
                <option value="note">Note</option><option value="hint">Hint</option><option value="intervention">Intervention</option>
                <option value="interruption">Interruption</option><option value="prompted_discovery">Prompted Discover</option>
              </select></label>
              <label>Note <textarea value={note} onChange={(event) => setNote(event.target.value)} required /></label>
              <button className="btn" disabled={!note.trim()}>Save note</button>
            </form>
            <form className="sc-row" onSubmit={(event) => {
              event.preventDefault();
              void run(async () => {
                await studyApi.assessment(study.studyId, { ...association, instrument: instrument.trim(), responses: { raw: responses } });
                setSaved("Assessment saved.");
                setResponses("");
              });
            }}>
              <label>Assessment instrument <input value={instrument} onChange={(event) => setInstrument(event.target.value)} required /></label>
              <label>Raw worksheet responses <textarea value={responses} onChange={(event) => setResponses(event.target.value)} required /></label>
              <button className="btn" disabled={!instrument.trim() || !responses.trim()}>Save assessment</button>
            </form>
          </fieldset>
          <fieldset disabled={busy}>
            <legend>Export</legend>
            <div className="sc-row">
              <button type="button" className="btn" onClick={() => void run(async () =>
                download(`gameplan-${study.participantId}.json`, JSON.stringify(await studyApi.export(study.studyId), null, 2), "application/json"))}>Download complete JSON</button>
              <label>CSV table <select value={table} onChange={(event) => setTable(event.target.value)}>
                <option value="attempts">Attempts</option><option value="events">Events</option><option value="scores">Scores</option><option value="proposalLedger">Proposal ledger</option>
              </select></label>
              <button type="button" className="btn" onClick={() => void run(async () =>
                download(`gameplan-${study.participantId}-${table}.csv`, String(await studyApi.export(study.studyId, table)), "text/csv"))}>Download CSV</button>
            </div>
          </fieldset>
        </>
      ) : null}
      {busy ? <p role="status">Working…</p> : null}
      {error ? <p role="alert">{error}</p> : null}
      {saved ? <p role="status">{saved}</p> : null}
    </section>
  );
}
