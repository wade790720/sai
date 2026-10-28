export type FlowKind = 'library' | 'memory'
export function isFlowKind(value: string): value is FlowKind { return value === 'library' || value === 'memory' }
