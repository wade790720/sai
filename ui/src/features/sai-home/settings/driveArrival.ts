/** Set by 「連線 Google Drive」 on the Library home. Its link only names Settings, so Settings learns here that it should
 *  open at Google Drive; any other way in opens at the top. */
let wanted = false

export const driveArrival = {
  open: () => { wanted = true },
  wanted: () => wanted,
  /** Once the section was shown, and not when Settings reads it: StrictMode mounts an effect twice. */
  shown: () => { wanted = false },
}
