import { Figure } from "../components/Figure";
import { Markdown } from "../components/Markdown";
import type { BarPayload, FilterValues, Widget as W } from "../types";
import { Bars } from "./Bars";
import { DataTable } from "./DataTable";
import { Donut } from "./Donut";
import { Histogram } from "./Histogram";
import { Kpi } from "./Kpi";
import { Timeline } from "./Timeline";

type Props = {
  w: W;
  hero: boolean;
  filters: FilterValues;
  language?: string;
  dataVersion: number;
};

/** Stable colour slots for a donut's categories: their order in the form. */
function slots(w: BarPayload): Map<string, number> {
  const m = new Map<string, number>();
  w.categories.forEach((c, i) => m.set(c.name, c.slot ?? i));
  return m;
}

export function Widget({ w, hero, filters, language, dataVersion }: Props) {
  switch (w.type) {
    case "kpi":
      return <Kpi w={w} hero={hero} />;
    case "bar":
      return <Bars w={w} opts={w.options ?? {}} />;
    case "donut":
      return <Donut w={w} slots={slots(w)} />;
    case "histogram":
      return <Histogram w={w} />;
    case "timeline":
      return <Timeline w={w} />;
    case "table":
      return <DataTable w={w} filters={filters} language={language} dataVersion={dataVersion} />;
    case "text":
      return <Figure><Markdown text={w.markdown} /></Figure>;
  }
}
