// Product faults that have a ticket and are not fixed yet: the only place that lists them. `fault` is the exact text the journey reports.
// `max` is for a label that is partly hidden: the most percent of it that may be hidden. It is the measured value (Windows and Linux) plus 5. A worse state of the same label is not known.
// drive.mjs fails a journey for any other fault, and for an entry whose fault is gone, so the fix of a ticket deletes its entries here.
export const KNOWN_FAULTS = [
  { ticket: 'SAI-716', scenario: '1m', journey: 'starmap-labels', fault: 'crowded 心理學02 (dl) under ?', max: 46 },
  { ticket: 'SAI-716', scenario: '3m', journey: 'starmap-labels', fault: 'crowded overlap ? (nq) × 設計03 (dl)', max: 12 },
  { ticket: 'SAI-716', scenario: '3m', journey: 'starmap-labels', fault: 'crowded 設計03 (dl) under ?', max: 13 },
  { ticket: 'SAI-716', scenario: '3m', journey: 'starmap-labels', fault: 'crowded region name hidden 心理學02' },
  { ticket: 'SAI-716', scenario: '3m', journey: 'starmap-labels', fault: 'crowded region name hidden 專案07' },
  { ticket: 'SAI-716', scenario: '1m', journey: 'narrow-screens', fault: '768 星圖 composer field 0px' },
  { ticket: 'SAI-716', scenario: '1m', journey: 'narrow-screens', fault: '768 星圖 star map 160px wide beside the side panel' },
  { ticket: 'SAI-716', scenario: '1m', journey: 'narrow-screens', fault: "768 星圖 label cut by the star map's edge: 新進來源", max: 71 },
  { ticket: 'SAI-716', scenario: '1m', journey: 'narrow-screens', fault: "768 星圖 label cut by the star map's edge: 15 份新來源", max: 78 },
  { ticket: 'SAI-716', scenario: '3m', journey: 'region-labels', fault: 'zh-TW-1440-dom_461e7d294a79 品牌feedback 46 · 0 (tlb) under composer', max: 58 },
  { ticket: 'SAI-716', scenario: '3m', journey: 'region-labels', fault: 'zh-TW-1024-dom_cb6688ced2ba 學習06 (dl) under composer', max: 24 },
  { ticket: 'SAI-716', scenario: '3m', journey: 'region-labels', fault: 'en-1024-dom_cb6688ced2ba 學習06 (dl) under composer', max: 24 },
]

export function judge(faults, entries) {
  const unexpected = faults.map((f) => f.fault ? f : { fault: f }), known = [], notes = []
  const text = (f) => f.fault + (f.pct === undefined ? '' : ` by ${f.pct}%`)
  for (const k of entries) {
    const same = unexpected.filter((f) => f.fault === k.fault)
    const found = same.find((f) => f.pct === undefined || f.pct <= k.max)
    if (found) { unexpected.splice(unexpected.indexOf(found), 1); known.push(`${k.ticket}: ${text(found)}`) }
    else notes.push(same.length ? `${k.ticket}: worse than the known ${k.max}%: ${k.fault}` : `${k.ticket}: this known fault is gone, delete it from known-faults.mjs: ${k.fault}`)
  }
  return { known, errors: [...unexpected.map(text), ...notes] }
}
