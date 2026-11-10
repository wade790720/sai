import type { CSSProperties, HTMLAttributes, ReactNode } from 'react'
import { spaceVar, type Space } from './space'
import './layout.css'

type Tag = 'div' | 'section' | 'article' | 'aside' | 'main' | 'header' | 'footer'
type Pad = Space | { x?: Space; y?: Space; t?: Space; r?: Space; b?: Space; l?: Space }

function padCss(pad: Pad): string {
  if (typeof pad === 'number') return spaceVar(pad)
  const t = pad.t ?? pad.y
  const r = pad.r ?? pad.x
  const b = pad.b ?? pad.y
  const l = pad.l ?? pad.x
  if (t != null && r != null && b != null && l != null) {
    return `${spaceVar(t)} ${spaceVar(r)} ${spaceVar(b)} ${spaceVar(l)}`
  }
  if (pad.y != null && pad.x != null) return `${spaceVar(pad.y)} ${spaceVar(pad.x)}`
  if (t != null && r != null) return `${spaceVar(t)} ${spaceVar(r)}`
  if (pad.x != null) return `0 ${spaceVar(pad.x)}`
  if (pad.y != null) return `${spaceVar(pad.y)} 0`
  return spaceVar(16)
}

type InsetProps = {
  pad?: Pad
  className?: string
  style?: CSSProperties
  as?: Tag
  children: ReactNode
} & Omit<HTMLAttributes<HTMLElement>, 'style' | 'className' | 'children'>

export function Inset({
  pad = 16,
  className = '',
  style,
  as: TagName = 'div',
  children,
  ...rest
}: InsetProps) {
  return (
    <TagName
      className={`sai-inset${className ? ` ${className}` : ''}`}
      style={{ ...style, ['--sai-inset-pad' as string]: padCss(pad) }}
      {...rest}
    >
      {children}
    </TagName>
  )
}
