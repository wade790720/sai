import { useEffect, useState } from 'react'

/** Ephemeral UI selection only; no canonical document/settings persistence. */
export function useReadingChoice<T extends string>(key: string, initial: T) {
  const [value, setValue] = useState<T>(() => {
    try { return (sessionStorage.getItem(`sai.docs.choice.${key}`) as T | null) ?? initial } catch { return initial }
  })
  useEffect(() => { try { sessionStorage.setItem(`sai.docs.choice.${key}`, value) } catch { /* sessionStorage can throw when blocked or full. */ } }, [key, value])
  return [value, setValue] as const
}
