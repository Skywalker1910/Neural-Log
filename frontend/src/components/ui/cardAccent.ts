import { createContext } from 'react'

import type { Accent } from '../../navigation'

/**
 * Overrides the icon colour of every Card inside it. A Settings zone uses this
 * so its cards wear the zone's colour, whatever each card would pick alone.
 */
export const CardAccentContext = createContext<Accent | null>(null)
