import '@fontsource-variable/golos-text'
import '@fontsource/pt-serif/400.css'
import '@fontsource/pt-serif/700.css'
import './globals.css'
import type { Metadata, Viewport } from 'next'
import type { ReactNode } from 'react'
import { LanguageProvider } from '@/components/language'
import { Shell } from '@/components/shell'

export const metadata: Metadata = { title: 'QAZLAW AI', robots: { index: false } }
export const viewport: Viewport = { themeColor: '#e8edf5' }

export default function Layout({ children }: { children: ReactNode }) {
  return (
    <html lang="ru">
      <body>
        <LanguageProvider>
          <Shell>{children}</Shell>
        </LanguageProvider>
      </body>
    </html>
  )
}
