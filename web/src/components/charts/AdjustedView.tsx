"use client";

import { adjustedConfig, adjustedExportSlug, describeAdjustedPoint } from "@/lib/chart-config";
import type { AdjustedScatter } from "@/lib/charts";
import type { SharedChartProps } from "./ChartFrame";
import { ScatterView } from "./ScatterView";

/** Opponent-adjusted offense against defense allowed, with averages and corner labels. */
export function AdjustedView({ shared, scatter }: { shared: SharedChartProps; scatter: AdjustedScatter }) {
  return (
    <ScatterView
      shared={shared}
      kind="adjusted"
      side="offense"
      data={scatter}
      config={adjustedConfig(shared.source)}
      exportMetric={adjustedExportSlug(shared.source)}
      describe={(point) => describeAdjustedPoint(point, scatter.roles, shared.source)}
    />
  );
}
