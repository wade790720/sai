/**
 * The one answer to "is this developer mode?". Developer-only UI (data volume switch, docs portal,
 * editor setting, status notes, source version hashes) shows only when this is true.
 * `npm run start:dev` (and its alias `npm run dev`) turns it on. `npm run start:prd` runs the same dev
 * server with `--mode prd` and a production build is never dev, so both draw what a person sees.
 * There is no URL parameter or stored switch: a person cannot turn it on from the browser.
 * The condition stays static so a production build drops the dev-only chunks.
 */
export const DEV_MODE: boolean = import.meta.env.DEV && import.meta.env.MODE !== 'prd'
