import { createContext, use } from 'react'
import type { ToastTone } from './Toast'

/** Shows a short notice. `tone: 'error'` makes it an alert. */
export type ShowToast = (message: string, tone?: ToastTone) => void

export const ToastContext = createContext<ShowToast>(() => undefined)

export const useToast = () => use(ToastContext)
