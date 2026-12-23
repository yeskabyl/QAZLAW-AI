import type { Language } from './schema'

// Browsers do not know Kazakh: Chrome writes "2026 M12 23". Numbers look the same in both languages.
const LOCALES: Record<Language, string> = { rus: 'ru-KZ', kaz: 'ru-KZ', eng: 'en-GB' }
const KAZAKH_MONTHS =
  'қаңтар ақпан наурыз сәуір мамыр маусым шілде тамыз қыркүйек қазан қараша желтоқсан'.split(' ')

/** A calendar day like `2026-12-23`, which has no time and so must not move with the time zone. */
export function day(value: string, language: Language): string {
  const date = new Date(`${value.slice(0, 10)}T00:00:00Z`)
  if (language === 'kaz')
    return `${date.getUTCFullYear()} жылғы ${date.getUTCDate()} ${KAZAKH_MONTHS[date.getUTCMonth()]}`
  return new Intl.DateTimeFormat(LOCALES[language], { dateStyle: 'long', timeZone: 'UTC' }).format(date)
}

/** A moment, on the clock of the person who reads it. */
export function moment(value: string, language: Language): string {
  const at = new Date(value)
  if (language === 'kaz')
    return `${at.getFullYear()} ж. ${at.getDate()} ${KAZAKH_MONTHS[at.getMonth()]}, ${clock(value).slice(0, 5)}`
  return new Intl.DateTimeFormat(LOCALES[language], { dateStyle: 'medium', timeStyle: 'short' }).format(at)
}

export function clock(value: string): string {
  return new Intl.DateTimeFormat('ru', { timeStyle: 'medium' }).format(new Date(value))
}

export function seconds(from: string, to: string | number): number {
  return Math.max(0, (new Date(to).getTime() - new Date(from).getTime()) / 1000)
}

const UNITS: Record<Language, [minutes: string, seconds: string]> = {
  rus: ['мин', 'с'],
  kaz: ['мин', 'с'],
  eng: ['min', 's'],
}

export function duration(length: number, language: Language): string {
  const [minute, second] = UNITS[language]
  if (length < 10) {
    const short = new Intl.NumberFormat(LOCALES[language], { maximumFractionDigits: 1 }).format(length)
    return `${short} ${second}`
  }
  const whole = Math.round(length)
  return whole < 60 ? `${whole} ${second}` : `${Math.floor(whole / 60)} ${minute} ${whole % 60} ${second}`
}

export function kilobytes(size: number, language: Language): string {
  const number = new Intl.NumberFormat(LOCALES[language]).format(Math.max(1, Math.round(size / 1024)))
  return `${number} ${language === 'eng' ? 'KB' : 'КБ'}`
}

/** Today on the calendar of Kazakhstan, which has one time, UTC+5. */
export function today(now: number = Date.now()): string {
  return new Date(now + 5 * 3600_000).toISOString().slice(0, 10)
}

/** `fill('at least {n} characters', { n: 12 })` */
export function fill(text: string, values: Record<string, string | number>): string {
  return text.replace(/\{(\w+)\}/g, (whole, name: string) => String(values[name] ?? whole))
}
