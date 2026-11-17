import { lazy } from 'react'
import { DEV_MODE } from '../../lib/devMode'

/** The showcase page at /?view=components, or null outside developer mode. A static condition: outside developer mode nothing imports the page, so no one can reach it (the build still writes its unused chunk). */
export const ComponentShowcase = DEV_MODE
  ? lazy(() => import('./Showcase').then((m) => ({ default: m.Showcase })))
  : null
