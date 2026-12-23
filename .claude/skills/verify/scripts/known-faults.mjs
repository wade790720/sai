// Product faults that have a ticket and are not fixed yet: the only place that lists them. `fault` is the exact text the journey reports.
// `max` is for a label that is partly hidden: the most percent of it that may be hidden. It is the measured value (Windows and Linux) plus 5. A worse state of the same label is not known.
// drive.mjs fails a journey for any other fault, and for an entry whose fault is gone, so the fix of a ticket deletes its entries here.
export const KNOWN_FAULTS = []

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
