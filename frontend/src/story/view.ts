// How a scrolly row is read (plans/story-plan.md): "scroll" in a story, a sticky graphic
// beside its steps; "list" everywhere else (a dashboard, the editor, print, or a reader
// who chose it), each step's text then its graphic in that step's state.
import { createContext } from "react";

export type StoryView = "scroll" | "list";
export const StoryViewContext = createContext<StoryView>("list");
