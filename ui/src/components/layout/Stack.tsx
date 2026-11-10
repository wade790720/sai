import type { CSSProperties, HTMLAttributes, ReactNode } from 'react'
import { spaceVar, type Space } from './space'
import './layout.css'

type Tag = 'div' | 'section' | 'article' | 'nav' | 'aside' | 'main' | 'header' | 'footer'

type StackProps = {
  gap?: Space
  direction?: 'row' | 'column'
  className?: string
  style?: CSSProperties
  as?: Tag
  children: ReactNode
} & Omit<HTMLAttributes<HTMLElement>, 'style' | 'className' | 'children'>

export function Stack({
  gap = 12,
  direction = 'column',
  className = '',
  style,
  as: TagName = 'div',
  children,
  ...rest
}: StackProps) {
  return (
    <TagName
      className={`sai-stack sai-stack--${direction}${className ? ` ${className}` : ''}`}
      style={{ ...style, ['--sai-stack-gap' as string]: spaceVar(gap) }}
      {...rest}
    >
      {children}
    </TagName>
  )
}
