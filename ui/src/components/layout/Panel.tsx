import type { CSSProperties, HTMLAttributes, ReactNode } from 'react'
import { radiusVar, spaceVar, type Radius, type Space } from './space'
import './layout.css'

type Tag = 'section' | 'div' | 'article' | 'aside'

type PanelProps = {
  title?: ReactNode
  pad?: Space
  gap?: Space
  radius?: Radius
  className?: string
  style?: CSSProperties
  as?: Tag
  children: ReactNode
} & Omit<HTMLAttributes<HTMLElement>, 'style' | 'className' | 'children' | 'title'>

export function Panel({
  title,
  pad = 16,
  gap = 12,
  radius = 14,
  className = '',
  style,
  as: TagName = 'section',
  children,
  ...rest
}: PanelProps) {
  return (
    <TagName
      className={`sai-panel${className ? ` ${className}` : ''}`}
      style={{
        ...style,
        ['--sai-panel-pad' as string]: spaceVar(pad),
        ['--sai-panel-gap' as string]: spaceVar(gap),
        ['--sai-panel-radius' as string]: radiusVar(radius),
      }}
      {...rest}
    >
      {title != null && title !== false ? <h2 className="sai-panel__title">{title}</h2> : null}
      {children}
    </TagName>
  )
}
