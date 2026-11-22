/** The condition stays static so a production build drops the dev-only chunks. */
export const DEV_MODE: boolean = import.meta.env.DEV && import.meta.env.MODE !== 'prd'
