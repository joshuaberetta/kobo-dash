// A chapter's rows in a story: each at its width (column, wide or full), with its
// anchor. The widgets are the dashboard's own. A KPI alone in its row is a hero
// wherever it is: in a story, a big number is a moment of its own.
import type { Basemap, FilterValues, RowOptions, Widget as W } from "../types";
import { Widget } from "../widgets/Widget";

type Props = {
  rows: W[][];
  options?: RowOptions[];
  dark: boolean;
  basemap: Basemap | null;
  filters: FilterValues;
  language?: string;
  dataVersion: number;
};

export function Rows({ rows, options, dark, basemap, filters, language, dataVersion }: Props) {
  return (
    <>
      {rows.map((row, i) => {
        const o = options?.[i] ?? {};
        return (
          <div className={`dash-row story-row w-${o.width ?? "wide"}${row[0]?.type === "scrolly" ? " story-scrolly" : ""}`}
            id={o.id} key={o.id ?? i}>
            {row.map((w) => (
              <Widget key={w.id} w={w} dark={dark} basemap={basemap} hero={row.length === 1 && w.type === "kpi"}
                filters={filters} language={language} dataVersion={dataVersion} />
            ))}
          </div>
        );
      })}
    </>
  );
}
