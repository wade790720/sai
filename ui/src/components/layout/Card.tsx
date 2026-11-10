import type { CSSProperties, HTMLAttributes, ReactNode } from 'react'
import { radiusVar, spaceVar, type Radius, type Space } from './space'
import './layout.css'

type Tag = 'div' | 'section' | 'article' | 'aside'

type CardProps = {
  pad?: Space
  radius?: Radius
  className?: string
  style?: CSSProperties
  as?: Tag
  children: ReactNode
} & Omit<HTMLAttributes<HTMLElement>, 'style' | 'className' | 'children'>

export function Card({
  pad = 16,
  radius = 12,
  className = '',
  style,
  as: TagName = 'div',
  children,
  ...rest
}: CardProps) {
  return (
    <TagName
      className={`sai-card${className ? ` ${className}` : ''}`}
      style={{
        ...style,
        ['--sai-card-pad' as string]: spaceVar(pad),
        ['--sai-card-radius' as string]: radiusVar(radius),
      }}
      {...rest}
    >
      {children}
    </TagName>
  )
}
