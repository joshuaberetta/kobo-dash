import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { Story } from "./story/Story";
import "./theme.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    {/* The server says which (viewer.py _shell), so a story's first request is /story. */}
    {document.querySelector('meta[name="kd-format"]')?.getAttribute("content") === "story" ? <Story /> : <App />}
  </StrictMode>,
);
