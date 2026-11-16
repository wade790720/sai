const pad = (n: number) => String(n).padStart(2, '0')

/** YYYY-MM-DD in the person's local time. */
export const localDate = (d: Date) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
