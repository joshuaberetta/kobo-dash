import { useContext } from "react";
import { Figure, FilterLabels, Unfiltered } from "../components/Figure";
import { Markdown } from "../components/Markdown";
import type { BarPayload, Basemap, FilterValues, Widget as W } from "../types";
import { Bars } from "./Bars";
import { Choropleth } from "./Choropleth";
import { Custom } from "./Custom";
import { Heatmap } from "./Heatmap";
import { MapPoints } from "./MapPoints";
import { Matrix } from "./Matrix";
import { Narrative } from "./Narrative";
import { References } from "./References";
import { Ranking } from "./Ranking";
import { About } from "./About";
import { Picture } from "./Picture";
import { Scrolly } from "../story/Scrolly";
import { DataTable } from "./DataTable";
import { Donut } from "./Donut";
import { Histogram } from "./Histogram";
import { Kpi } from "./Kpi";
import { Tiles } from "./Tiles";
import { Timeline } from "./Timeline";

type Props = {
  w: W;
  hero: boolean;
  dark: boolean;
  basemap: Basemap | null;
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

export function Widget(props: Props) {
  const labels = useContext(FilterLabels);
  const ids: string[] = ("not_filtered" in props.w && props.w.not_filtered) || [];
  const unfiltered = ids.map((id) => labels[id] ?? id);
  return <Unfiltered.Provider value={unfiltered}>{inner(props)}</Unfiltered.Provider>;
}

function inner({ w, hero, dark, basemap, filters, language, dataVersion }: Props) {
  switch (w.type) {
    case "kpi":
      return <Kpi w={w} hero={hero} />;
    case "bar":
      return <Bars w={w} opts={w.options ?? {}} />;
    case "donut":
      return <Donut w={w} slots={slots(w)} />;
    case "tiles":
      return <Tiles w={w} />;
    case "histogram":
      return <Histogram w={w} />;
    case "timeline":
      return <Timeline w={w} />;
    case "table":
      return <DataTable w={w} filters={filters} language={language} dataVersion={dataVersion} />;
    case "text":
      return <Figure className={`text text-${w.style ?? "body"}`}><Markdown text={w.markdown} /></Figure>;
    case "matrix":
      return <Matrix w={w} />;
    case "ranking":
      return <Ranking w={w} />;
    case "map":
      return <MapPoints w={w} basemap={basemap} />;
    case "choropleth":
      return <Choropleth w={w} basemap={basemap} />;
    case "heatmap":
      return <Heatmap w={w} />;
    case "custom":
      return <Custom w={w} dark={dark} />;
    case "image":
      return <Picture w={w} />;
    case "about":
      return <About w={w} />;
    case "scrolly":
      return <Scrolly w={w} dark={dark} basemap={basemap} filters={filters} language={language} dataVersion={dataVersion} />;
    case "narrative":
      return <Narrative w={w} filters={filters} />;
    case "references":
      return <References w={w} />;
  }
}
