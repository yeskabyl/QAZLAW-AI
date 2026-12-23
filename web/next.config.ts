import type { NextConfig } from 'next'

// The page is a set of files. The API serves them, so both have one address and one cookie.
const config: NextConfig = {
  output: 'export',
  trailingSlash: true,
  reactStrictMode: true,
  turbopack: { root: import.meta.dirname },
}

export default config
