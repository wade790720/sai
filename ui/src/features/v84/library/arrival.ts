/**
 * The region whose essence a 需要你 link (看矛盾, 去重新萃取) points at. The link only names a route,
 * so the region page learns here that it should open at the essence; any other way in opens at the top.
 */
let essenceOf: string | null = null

export function openAtEssence(placeKey: string) {
  essenceOf = placeKey
}

/** True once, on the region page the link opened. Reading it clears it, whichever region asks. */
export function arrivedAtEssence(placeKey: string): boolean {
  const hit = essenceOf === placeKey
  essenceOf = null
  return hit
}
