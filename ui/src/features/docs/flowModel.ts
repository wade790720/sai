export type FlowKind = 'library' | 'memory'
export const flowStages = {
  library: [
    ['Capture', '收集', 'Preserve originals', '保留原件與出處'],
    ['Understand', '理解', 'Interpret content', '理解內容與候選'],
    ['Classify', '分類', 'Place and name', '建立架位與名稱'],
    ['Connect', '關聯', 'Link evidence', '連結證據與知識'],
  ],
  memory: [
    ['Observe', '觀察', 'Source · time · context', '來源・時間・情境'],
    ['Hypothesize', '假說', 'Conditional patterns', '有情境的行為規律'],
    ['Challenge', '驗證', 'Evidence and counterexamples', '支持證據與反例'],
    ['Confirm', '確認', 'Explicit human decision', '本人明確確認'],
  ],
} as const
export function isFlowKind(value: string): value is FlowKind { return value === 'library' || value === 'memory' }
