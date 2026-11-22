import { lazy } from 'react'
import { DEV_MODE } from '../../lib/devMode'

/** The showcase page at /?view=components, or null outside developer mode. */
export const ComponentShowcase = DEV_MODE
  ? lazy(() => import('./Showcase').then((m) => ({ default: m.Showcase })))
  : null
