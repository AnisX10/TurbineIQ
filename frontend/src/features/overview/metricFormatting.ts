import type { TwinMetric, TwinSnapshot } from '../../types'
import { metricNumber, presentMetricValue } from '../../lib/format'
import type { PresentedMetricValue } from '../../lib/format'

export function presentMetric(metric: TwinMetric): PresentedMetricValue {
  return presentMetricValue(metric.value, metric.key, metric.unit, metric.provenance)
}

export function statusLabel(label: string): string {
  const normalized = label.trim().toLowerCase()
  if (normalized.includes('drift')) return 'Drift'
  if (normalized.includes('modelled')) return 'Modelled'
  if (normalized.includes('comparison')) return 'Comparison'
  return label
}

/** One metric over the run: its value and its own reference value in each sample. */
export function metricSeriesOf(
  samples: Array<Pick<TwinSnapshot, 'components'>>,
  componentId: string,
  key: string | undefined,
): { values: Array<number | null>; references: Array<number | null> } {
  const metrics = key === undefined ? [] : samples.map((sample) => sample.components
    .find((component) => component.component_id === componentId)?.metrics
    .find((metric) => metric.key === key))
  return {
    values: metrics.map((metric) => metric ? metricNumber(metric.value, metric.key, metric.unit) : null),
    references: metrics.map((metric) => metric && metric.reference_value !== null
      ? metricNumber(metric.reference_value, metric.key, metric.unit)
      : null),
  }
}
