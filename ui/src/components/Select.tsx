import type { ComponentProps } from 'react'
import { Select as ListboxSelect } from './Listbox'

export type { SelectOption } from './Listbox'

/**
 * The dropdown with the shared look. Keyboard: ArrowDown, ArrowUp, Enter or Space opens the list; the arrows,
 * Home and End move; Enter or Space picks; Escape or Tab closes. The behaviour is the code in Listbox.
 */
export function Select(props: Omit<ComponentProps<typeof ListboxSelect>, 'shared'>) {
  return <ListboxSelect {...props} shared />
}
