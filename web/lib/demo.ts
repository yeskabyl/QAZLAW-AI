import type { OwnedTask } from './schema'

/**
 * The demo on GitHub Pages is this page without a server. It shows recorded answers of the API (`demo/`), so
 * nothing can be asked, uploaded or deleted there. Both values are fixed when the page is built.
 */
export const IS_DEMO = process.env.NEXT_PUBLIC_DEMO === '1'
const BASE_PATH = process.env.NEXT_PUBLIC_BASE_PATH ?? ''

/** Recorded tasks: with the agents played by hand, and without a model. */
export type RecordedTasks = { explained: OwnedTask[]; found: OwnedTask[] }

/** The recorded answer to `laws?language=rus` is in the file `laws-language-rus`. */
export const fileOf = (path: string) => path.replace(/[?=]/g, '-')

export function addressOf(path: string): string {
  return IS_DEMO ? `${BASE_PATH}/demo/${fileOf(path)}` : `/api/v1/${path}`
}
