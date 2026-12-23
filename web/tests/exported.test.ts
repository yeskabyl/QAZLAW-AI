import assert from 'node:assert/strict'
import { mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { afterEach, test } from 'node:test'
import { giveRightNames, pagesWithoutContent } from '../scripts/exported.ts'

const made: string[] = []

function folderWith(...files: string[]): string {
  const folder = mkdtempSync(join(tmpdir(), 'qazlaw-page-'))
  made.push(folder)
  for (const file of files) {
    mkdirSync(dirname(join(folder, file)), { recursive: true })
    writeFileSync(join(folder, file), file)
  }
  return folder
}

afterEach(() => {
  for (const folder of made.splice(0)) rmSync(folder, { recursive: true })
})

const HOME = ['index.html', '__next.__PAGE__.txt', '404/index.html', '_next/static/chunks/a1.js']

test('files that Next.js puts into folders on Windows get the names that the browser asks for', () => {
  const folder = folderWith(
    ...HOME,
    'task/index.html',
    'task/__next._tree.txt',
    'task/__next.task/__PAGE__.txt',
    'task/__next.task/print/__PAGE__.txt',
  )
  assert.deepEqual(pagesWithoutContent(folder), [join(folder, 'task')])
  giveRightNames(folder)
  assert.deepEqual(readdirSync(join(folder, 'task')).sort(), [
    '__next._tree.txt',
    '__next.task.__PAGE__.txt',
    '__next.task.print.__PAGE__.txt',
    'index.html',
  ])
  assert.equal(
    readFileSync(join(folder, 'task/__next.task.__PAGE__.txt'), 'utf8'),
    'task/__next.task/__PAGE__.txt',
  )
  assert.deepEqual(pagesWithoutContent(folder), [])
})

test('names that are right already stay as they are', () => {
  const files = [...HOME, 'task/index.html', 'task/__next.task.__PAGE__.txt'].sort()
  const folder = folderWith(...files)
  giveRightNames(folder)
  const left = readdirSync(folder, { recursive: true, withFileTypes: true }).filter(entry => entry.isFile())
  assert.equal(left.length, files.length)
  assert.deepEqual(pagesWithoutContent(folder), [])
})
