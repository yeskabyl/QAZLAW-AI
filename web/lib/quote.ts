/**
 * Finds a quote inside its article, to mark it there.
 *
 * The server has already checked that the quote is in the article. It ignores differences that a reader cannot
 * see (`comparable` in backend/app/schemas/legal.py), so this search ignores the same ones.
 */
const QUOTES = '"«»“”„‟″'
const DASHES = '-‐‑‒–—―−'
const LATIN = 'ABCEHIKMOPTXYaceiopxy'
const CYRILLIC = 'АВСЕНІКМОРТХУасеіорху'

function plain(letter: string): string {
  if (/\s/.test(letter)) return ' '
  if (QUOTES.includes(letter)) return '"'
  if (DASHES.includes(letter)) return '-'
  return CYRILLIC[LATIN.indexOf(letter)] ?? letter
}

/** The text without such differences, and where each of its letters stands in the original. */
function comparable(text: string): { letters: string; places: number[] } {
  let letters = ''
  const places: number[] = []
  for (const [place, letter] of text.split('').entries()) {
    const next = plain(letter)
    if (next === ' ' && (letters === '' || letters.endsWith(' '))) continue
    letters += next
    places.push(place)
  }
  return { letters, places }
}

/** The text before the quote, the quote as it stands in the article, and the text after it. */
export function around(text: string, quote: string): [string, string, string] | null {
  const whole = text.normalize('NFC')
  const { letters, places } = comparable(whole)
  const wanted = comparable(quote.normalize('NFC')).letters.trimEnd()
  const start = wanted ? letters.indexOf(wanted) : -1
  const from = places[start]
  const last = places[start + wanted.length - 1]
  if (from === undefined || last === undefined) return null
  return [whole.slice(0, from), whole.slice(from, last + 1), whole.slice(last + 1)]
}
