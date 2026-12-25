import { describe, expect, it } from 'vitest'
import { metricSeriesOf } from './metricFormatting'

const sample = (value: number, reference: number | null) => ({
  components: [{
    component_id: 'turbine', label: 'Turbine', status: 'nominal', status_label: 'Modelled', summary: '',
    metrics: [{ key: 'exhaust_temperature_k', label: 'Exhaust temperature', value, unit: 'K', provenance: '', reference_value: reference }],
  }],
})

describe('metricSeriesOf', () => {
  it('compares each sample with its own reference', () => {
    const { values, references } = metricSeriesOf([sample(800, 801), sample(812, 810)], 'turbine', 'exhaust_temperature_k')
    expect(values).toEqual([800, 812])
    expect(references).toEqual([801, 810])
  })

  it('keeps a gap where a sample has no such metric or no reference', () => {
    expect(metricSeriesOf([{ components: [] }, sample(812, null)], 'turbine', 'exhaust_temperature_k'))
      .toEqual({ values: [null, 812], references: [null, null] })
    expect(metricSeriesOf([sample(800, 801)], 'turbine', undefined)).toEqual({ values: [], references: [] })
  })
})
