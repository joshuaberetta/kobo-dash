// Live updates (plan, "Live updates in open browsers"): Server-Sent Events carry
// versions; the app refetches what is on screen. While the tab is hidden it only notes
// that something changed and catches up when shown. If the stream keeps failing (a
// proxy that blocks it, or the server's stream cap), it polls /version every 60 s.
import { useEffect, useRef, useState } from "react";
import { eventsUrl, fetchVersion } from "./api";

export type LiveState = "connecting" | "live" | "polling" | "offline";
type Versions = { data_version: number; spec_revision: number | null; status: string | null;
  narrative_version?: number };

const FALLBACK_AFTER = 3;
const POLL_MS = 60_000;

export function useLive(
  known: Versions | null,
  onChange: (what: "data" | "layout") => void,
  onStatus: (status: string) => void,
): LiveState {
  const [state, setState] = useState<LiveState>("connecting");
  const knownRef = useRef(known);
  knownRef.current = known;
  const handlers = useRef({ onChange, onStatus });
  handlers.current = { onChange, onStatus };

  useEffect(() => {
    let pending: "data" | "layout" | null = null;
    let failures = 0;
    let source: EventSource | null = null;
    let timer: number | undefined;
    let stopped = false;

    const fire = (what: "data" | "layout") => {
      if (document.visibilityState === "hidden") {
        pending = pending === "layout" ? "layout" : what;
        return;
      }
      handlers.current.onChange(what);
    };

    const compare = (v: Versions) => {
      const k = knownRef.current;
      if (!k) return;
      if (v.spec_revision !== null && v.spec_revision !== k.spec_revision) fire("layout");
      // A narrative published or withdrawn: the page's layout, as viewers see it.
      else if ((v.narrative_version ?? 0) !== (k.narrative_version ?? 0)) fire("layout");
      else if (v.data_version !== k.data_version) fire("data");
      if (v.status && v.status !== k.status) handlers.current.onStatus(v.status);
    };

    const poll = () => {
      setState("polling");
      const tick = async () => {
        if (stopped) return;
        try {
          if (document.visibilityState !== "hidden") compare(await fetchVersion());
        } catch {
          /* the next tick tries again */
        }
        timer = window.setTimeout(tick, POLL_MS);
      };
      timer = window.setTimeout(tick, POLL_MS);
    };

    const connect = () => {
      source = new EventSource(eventsUrl);
      source.addEventListener("open", () => {
        failures = 0;
        setState("live");
      });
      source.addEventListener("hello", (e) => compare(JSON.parse((e as MessageEvent).data)));
      source.addEventListener("data", (e) => {
        const d = JSON.parse((e as MessageEvent).data);
        const k = knownRef.current;
        if (k && d.status && d.status !== k.status) handlers.current.onStatus(d.status);
        if (!k || d.data_version !== k.data_version) fire("data");
      });
      source.addEventListener("layout", () => fire("layout"));
      source.addEventListener("status", (e) => {
        const d = JSON.parse((e as MessageEvent).data);
        if (d.status === "offline") {
          source?.close();
          setState("offline");
          location.reload();
        }
      });
      source.addEventListener("auth", () => {
        source?.close();
        location.reload(); // the server now shows the password page
      });
      source.addEventListener("error", () => {
        failures += 1;
        if (failures >= FALLBACK_AFTER && source) {
          source.close();
          source = null;
          poll();
        } else {
          setState("connecting");
        }
      });
    };

    const onVisible = () => {
      if (document.visibilityState === "visible" && pending) {
        const what = pending;
        pending = null;
        handlers.current.onChange(what);
      }
    };
    document.addEventListener("visibilitychange", onVisible);
    connect();
    return () => {
      stopped = true;
      source?.close();
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, []);

  return state;
}
