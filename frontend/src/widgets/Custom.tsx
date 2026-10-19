// Owner-written HTML in a sandboxed frame (opaque origin: no cookies, no API, no
// fetches). It gets the payloads it uses by postMessage, again after every update.
import { useEffect, useRef } from "react";
import { Figure } from "../components/Figure";
import { frameVars } from "../house";
import type { CustomPayload } from "../types";

export function Custom({ w, dark }: { w: CustomPayload; dark: boolean }) {
  const frame = useRef<HTMLIFrameElement>(null);
  const data = useRef({ widgets: w.data, theme: dark ? "dark" : "light" });
  data.current = { widgets: w.data, theme: dark ? "dark" : "light" };
  const send = () =>
    // The frame's origin is opaque ("null"), so "*" is the only target that reaches it;
    // it carries nothing the viewer can't already see.
    // The style's colours go too, so the owner's HTML can match the page.
    frame.current?.contentWindow?.postMessage({ type: "dash:data", ...data.current, ...frameVars(frame.current) }, "*");
  useEffect(() => {
    const onMessage = (e: MessageEvent) => {
      if (e.source === frame.current?.contentWindow && e.data?.type === "dash:ready") send();
    };
    addEventListener("message", onMessage);
    return () => removeEventListener("message", onMessage);
  }, []);
  useEffect(send, [w.data, dark]);
  return (
    <Figure title={w.title}>
      <iframe ref={frame} className="custom" src={w.frame} title={w.title ?? "Custom content"}
        sandbox="allow-scripts" style={{ height: w.height }} />
    </Figure>
  );
}
