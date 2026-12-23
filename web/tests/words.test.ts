import assert from 'node:assert/strict'
import { readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { test } from 'node:test'
import { WORDS } from '../lib/words.ts'

type Texts = Map<string, string>

/** Every text of a dictionary with its path, such as `ask.submit`. */
function texts(part: unknown, path = ''): Texts {
  if (typeof part === 'string') return new Map([[path, part]])
  return new Map(
    Object.entries(part as object).flatMap(([key, value]) => [...texts(value, `${path}.${key}`)]),
  )
}

const places = (text: string) => [...text.matchAll(/\{\w+\}/g)].map(String).sort()

test('the three languages say the same things and leave room for the same values', () => {
  const russian = texts(WORDS.rus)
  for (const other of [texts(WORDS.kaz), texts(WORDS.eng)]) {
    assert.deepEqual([...other.keys()], [...russian.keys()])
    for (const [path, text] of russian) assert.deepEqual(places(other.get(path) ?? ''), places(text), path)
  }
})

test('no text is empty or left in another language', () => {
  for (const [path, text] of texts(WORDS.eng)) assert.doesNotMatch(text, /[а-яё]/i, path)
  const kazakh = texts(WORDS.kaz)
  const same = [...texts(WORDS.rus)].filter(([path, text]) => kazakh.get(path) === text).map(([path]) => path)
  assert.ok([...kazakh.values()].every(text => text.trim()))
  // Words that both languages share. Anything else on this list would be a forgotten translation.
  assert.deepEqual(same, SHARED)
})

const SHARED = [
  '.agents.contract_reviewer.0',
  '.agents.compliance.0',
  '.trace.kinds.agent_run',
  '.laws.act',
  '.laws.number',
]

test('an effect returns nothing but its own clean-up', () => {
  // `useEffect(() => element.scrollIntoView())` returns a promise in new versions of Chrome. React takes it for
  // a clean-up function, calls it when the component goes away, and the whole page breaks.
  for (const folder of ['app', 'components', 'lib']) {
    for (const name of readdirSync(folder, { recursive: true, encoding: 'utf8' })) {
      if (!/\.tsx?$/.test(name)) continue
      const code = readFileSync(join(folder, name), 'utf8')
      assert.doesNotMatch(code, /useEffect\(\s*\(\) =>\s*[^\s{]/, name)
    }
  }
})
