import { createContext } from 'react'
import type { AttachmentsApi } from './useAttachments'

export const AttachmentsContext = createContext<AttachmentsApi | null>(null)
export const AttachmentsProvider = AttachmentsContext.Provider
