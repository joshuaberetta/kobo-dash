// A scrolly row (plans/story-plan.md, "Scrolly rows"): the graphic stays pinned while
// the steps scroll past it, and the step at the middle of the screen says which graphic
// widget shows and what it marks (worked out on the server: views._scrolly). Focusing
// a step's text, a link in it say, makes it the current step too, so keyboard readers
// drive the graphic. Screen readers hear what changed through a live region.
import { useContext, useEffect, useRef, useState } from "react";
import { MarkContext, type Marks } from "../cross";
import type { Basemap, FilterValues, ScrollyPayload, StepPayload, Widget as W } from "../types";
import { Widget } from "../widgets/Widget";
import { StoryViewContext } from "./view";

type Props = {
  w: ScrollyPayload;
  dark: boolean;
  basemap: Basemap | null;
  filters: FilterValues;
  language?: string;
  dataVersion: number;
};

/** How far down the screen a step's top must come to be the current one: the middle,
 * or on a narrow screen (story.css) below the graphic pinned across the top. */
const STEP_LINE = 0.5;
const NARROW_LINE = 0.8;
const narrow = () => matchMedia("(max-width: 760px)").matches;

function marksOf(step: StepPayload): Marks {
  return { step: step.id, names: step.marks, span: step.span, focus: step.focus, reference: step.reference };
}

export function Scrolly(props: Props) {
  return useContext(StoryViewContext) === "scroll" ? <ScrollView {...props} /> : <ListView {...props} />;
}

function ScrollView({ w, ...rest }: Props) {
  const [active, setActive] = useState(0);
  const steps = useRef<(HTMLDivElement | null)[]>([]);
  const count = w.steps.length;
  useEffect(() => {
    let frame = 0;
    const update = () => {
      frame = 0;
      const line = innerHeight * (narrow() ? NARROW_LINE : STEP_LINE);
      let current = 0;
      steps.current.slice(0, count).forEach((el, i) => {
        if (el && el.getBoundingClientRect().top <= line) current = i;
      });
      setActive(current);
    };
    const onScroll = () => { if (!frame) frame = requestAnimationFrame(update); };
    update();
    // Captured, so a scroll inside any container counts too (the editor's preview pane).
    document.addEventListener("scroll", onScroll, { passive: true, capture: true });
    addEventListener("resize", onScroll);
    return () => {
      cancelAnimationFrame(frame);
      document.removeEventListener("scroll", onScroll, { capture: true });
      removeEventListener("resize", onScroll);
    };
  }, [count]);
  const step = w.steps[Math.min(active, count - 1)];
  return (
    <div className={`scrolly side-${w.side}`} data-step={step.id}>
      <div className="scrolly-graphic">
        <div className="scrolly-sticky">
          {w.graphic.map((g) => (
            <div key={g.id} className={`scrolly-layer${g.id === step.show ? " on" : ""}`} aria-hidden={g.id !== step.show}>
              <MarkContext.Provider value={g.id === step.show ? marksOf(step) : null}>
                <Widget w={g} hero={false} {...rest} />
              </MarkContext.Provider>
            </div>
          ))}
          <p className="sr-only" aria-live="polite">{step.alt}</p>
        </div>
      </div>
      <div className="scrolly-steps">
        {w.steps.map((st, i) => (
          <div key={st.id} id={st.id} ref={(el) => { steps.current[i] = el; }}
            className={`scrolly-step${st.id === step.id ? " on" : ""}`} onFocus={() => setActive(i)}>
            <Widget w={st.text} hero={false} {...rest} />
          </div>
        ))}
      </div>
    </div>
  );
}

function ListView({ w, ...rest }: Props) {
  const graphic = new Map<string, W>(w.graphic.map((g) => [g.id, g]));
  return (
    <div className="scrolly-list">
      {w.steps.map((st) => (
        <div key={st.id} id={st.id} className="scrolly-list-step">
          <Widget w={st.text} hero={false} {...rest} />
          <MarkContext.Provider value={marksOf(st)}>
            <Widget w={graphic.get(st.show)!} hero={false} {...rest} />
          </MarkContext.Provider>
        </div>
      ))}
    </div>
  );
}
