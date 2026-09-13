import { useEffect, useState } from 'react'

export type ViewportMode = 'desktop' | 'tablet' | 'mobile'

/** Deliberate breakpoints for Knowledge Lens responsive strategy. */
export function resolveViewportMode(width: number): ViewportMode {
  if (width <= 520) return 'mobile'
  if (width <= 900) return 'tablet'
  return 'desktop'
}

export function useViewportMode(): ViewportMode {
  const [mode, setMode] = useState<ViewportMode>(() =>
    typeof window !== 'undefined' ? resolveViewportMode(window.innerWidth) : 'desktop',
  )

  useEffect(() => {
    const onResize = () => setMode(resolveViewportMode(window.innerWidth))
    onResize()
    window.addEventListener('resize', onResize)
    return () => window.removeEventListener('resize', onResize)
  }, [])

  return mode
}
