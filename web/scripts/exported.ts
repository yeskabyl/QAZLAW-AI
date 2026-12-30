/**
 * Runs after `next build`. Somebody who follows a link needs a file such as `task/__next.task.__PAGE__.txt`.
 *
 * On Windows Next.js 16 writes it as `task/__next.task/__PAGE__.txt`, because it replaces only forward slashes
 * in the name. The browser then finds nothing and shows an empty page. Here such files get the right name. On
 * other systems there is nothing to do. The build stops if a page still has no such file.
 *
 * The demo also gets its recorded answers. A normal build does not contain them.
 */
import { cpSync, readdirSync, renameSync, rmSync } from 'node:fs'
import { join, relative, sep } from 'node:path'
import { IS_DEMO } from '../lib/demo.ts'

export function giveRightNames(folder: string): void {
  for (const entry of readdirSync(folder, { withFileTypes: true })) {
    if (!entry.isDirectory()) continue
    const inside = join(folder, entry.name)
    if (!entry.name.startsWith('__next.')) {
      giveRightNames(inside)
      continue
    }
    for (const file of readdirSync(inside, { recursive: true, withFileTypes: true })) {
      if (!file.isFile()) continue
      const path = join(file.parentPath, file.name)
      renameSync(path, join(folder, relative(folder, path).split(sep).join('.')))
    }
    rmSync(inside, { recursive: true })
  }
}

/** The folders of pages that nobody could open with a link. */
export function pagesWithoutContent(folder: string): string[] {
  const entries = readdirSync(folder, { withFileTypes: true })
  const files = entries.filter(entry => entry.isFile()).map(entry => entry.name)
  const isPage = files.includes('index.html')
  const hasContent = files.some(name => name.startsWith('__next.') && name.endsWith('__PAGE__.txt'))
  const below = entries
    .filter(entry => entry.isDirectory() && entry.name !== '404') // no link leads there
    .flatMap(entry => pagesWithoutContent(join(folder, entry.name)))
  return isPage && !hasContent ? [folder, ...below] : below
}

if (import.meta.main) {
  giveRightNames('out')
  const broken = pagesWithoutContent('out')
  if (broken.length > 0) {
    console.error(`Links to these pages would show nothing: ${broken.join(', ')}`)
    process.exit(1)
  }
  if (IS_DEMO) cpSync('demo', 'out/demo', { recursive: true })
}
