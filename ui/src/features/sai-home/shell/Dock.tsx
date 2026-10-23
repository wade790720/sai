export type NextMode = 'home' | 'chat' | 'settings'

/** STUB — worker W1 replaces this file. Contract: V4 dock; Knowledge links to /knowledge until M3. */
export function Dock(_props: { mode: NextMode; onMode: (mode: NextMode) => void; onSearch: () => void }) {
  return <nav className="sn-dock" />
}
