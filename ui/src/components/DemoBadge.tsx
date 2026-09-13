/** Shared Demo / mock-data marker for the UI shell. */
export function DemoBadge({ className = '' }: { className?: string }) {
  return (
    <span
      className={`inline-flex items-center rounded-sm border border-sai-border bg-sai-accent-dim px-1.5 py-0.5 font-mono text-[11px] uppercase tracking-[0.12em] text-sai-accent ${className}`}
      title="介面狀態為模擬資料，非即時後端"
    >
      Demo · 模擬資料
    </span>
  )
}

export function DemoHint({ children }: { children?: React.ReactNode }) {
  return (
    <span className="font-mono text-[11px] text-sai-muted">
      {children ?? '模擬'}
    </span>
  )
}
