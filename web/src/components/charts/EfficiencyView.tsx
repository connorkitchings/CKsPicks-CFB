"use client";

import { useChartMetric } from "./useChartMetric";

import { EFFICIENCY_METRICS, EXPLOSIVENESS_METRICS, SOURCE_TEXT, describeEfficiencyPoint, efficiencyConfig } from "@/lib/chart-config";
import type { EfficiencyMetric, ScatterData, Side } from "@/lib/charts";
import { SegmentedControl } from "@/components/ui/SegmentedControl";
import type { SharedChartProps } from "./ChartFrame";
import { ScatterView } from "./ScatterView";

/** Per-metric points for the page's week and side, aggregated on the server (not the game rows). */
export type EfficiencyData = Partial<Record<EfficiencyMetric, ScatterData>>;

export type EfficiencyViewProps = {
  shared: SharedChartProps;
  side: Side;
  data: EfficiencyData;
  initialMetric: EfficiencyMetric;
  /** The release serves yardage (`charts_v2` or later): offer the 20+ rate / yards-per-success toggle. */
  explosiveness: boolean;
};

/** Cumulative success rate against EPA or PPA per play, or an explosiveness metric when yardage is served. */
export function EfficiencyView({ shared, side, data: byMetric, initialMetric, explosiveness }: EfficiencyViewProps) {
  const [metric, setMetric] = useChartMetric<EfficiencyMetric>(explosiveness ? initialMetric : "ppa", explosiveness ? ["ppa", "explosive_rate", "yards_per_success"] : ["ppa"]);
  const data = byMetric[metric] ?? byMetric.ppa!;

  return (
    <ScatterView
      shared={shared}
      kind="efficiency"
      side={side}
      data={data}
      config={efficiencyConfig(side, metric, shared.source)}
      description={metric === "ppa" ? `Each team's success rate against its ${SOURCE_TEXT[shared.source ?? "ppa"].perPlay}.` : undefined}
      describe={(point) => describeEfficiencyPoint(point, metric, shared.source)}
      controls={explosiveness && (
        <SegmentedControl
          size="sm"
          label="Explosiveness metric"
          options={EXPLOSIVENESS_METRICS.map((value) => ({ value, label: EFFICIENCY_METRICS[value].label, testId: `metric-toggle-${value.replaceAll("_", "-")}` }))}
          value={metric}
          onChange={setMetric}
          testId="efficiency-metric-switcher"
        />
      )}
    />
  );
}
