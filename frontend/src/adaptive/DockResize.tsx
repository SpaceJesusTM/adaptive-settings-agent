import { useEffect, useRef, useState } from "react";
import { trackStudyEvent } from "../study/events";

const STORAGE_KEY = "gameplan.workspace.height";
const DEFAULT_HEIGHT = 300;
const MIN_HEIGHT = 155;

function initialHeight() {
  try {
    const saved = Number(window.localStorage.getItem(STORAGE_KEY));
    if (Number.isFinite(saved) && saved >= MIN_HEIGHT) return saved;
  } catch {
    // Resizing is still available when storage is blocked.
  }
  return DEFAULT_HEIGHT;
}

export function useDockResize(open: boolean) {
  const [preferred, setPreferred] = useState(initialHeight);
  const [viewport, setViewport] = useState(() => window.innerHeight);
  const [chromeHeight, setChromeHeight] = useState(0);
  const drag = useRef<{ startY: number; startHeight: number; latest: number } | null>(null);
  const max = Math.max(72, Math.floor(Math.min(viewport * 0.58, viewport - chromeHeight - 245)));
  const min = Math.min(max, MIN_HEIGHT);
  const constrain = (value: number) => Math.max(min, Math.min(max, Math.round(value)));
  const height = constrain(preferred);

  useEffect(() => {
    if (!open) return;
    const chrome = document.querySelector(".app-chrome");
    const resize = () => {
      setViewport(window.innerHeight);
      setChromeHeight(chrome?.getBoundingClientRect().height ?? 0);
    };
    resize();
    window.addEventListener("resize", resize);
    const observer = chrome && typeof ResizeObserver !== "undefined" ? new ResizeObserver(resize) : null;
    if (observer && chrome) observer.observe(chrome);
    return () => {
      window.removeEventListener("resize", resize);
      observer?.disconnect();
      drag.current = null;
    };
  }, [open]);

  const save = (next: number, method: string, previous: number) => {
    if (next === previous) return;
    setPreferred(next);
    try {
      window.localStorage.setItem(STORAGE_KEY, String(next));
    } catch {
      // Keep the chosen height in memory.
    }
    trackStudyEvent("workspace_resized", { height: next, previousHeight: previous, method });
  };

  const finishDrag = () => {
    if (!drag.current) return;
    save(drag.current.latest, "pointer", drag.current.startHeight);
    drag.current = null;
  };

  const separator = open ? (
    <div
      className="aw-resize"
      role="separator"
      tabIndex={0}
      aria-label="Resize workspace"
      aria-orientation="horizontal"
      aria-valuemin={min}
      aria-valuemax={max}
      aria-valuenow={height}
      onKeyDown={(event) => {
        const key = event.key;
        if (!["ArrowUp", "ArrowDown", "Home", "End"].includes(key)) return;
        event.preventDefault();
        const next = key === "Home" ? min : key === "End" ? max : height + (key === "ArrowUp" ? 24 : -24);
        save(constrain(next), "keyboard", height);
      }}
      onPointerDown={(event) => {
        if (!event.isPrimary || event.button !== 0) return;
        drag.current = { startY: event.clientY, startHeight: height, latest: height };
        event.currentTarget.setPointerCapture(event.pointerId);
      }}
      onPointerMove={(event) => {
        if (!drag.current) return;
        const { startY, startHeight } = drag.current;
        const next = constrain(startHeight + startY - event.clientY);
        drag.current.latest = next;
        setPreferred(next);
      }}
      onPointerUp={finishDrag}
      onPointerCancel={finishDrag}
      onLostPointerCapture={finishDrag}
    />
  ) : null;
  return { height, separator };
}
