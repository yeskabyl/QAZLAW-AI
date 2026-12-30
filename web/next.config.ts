import type { NextConfig } from 'next'

// The page is a set of files. The API serves them, so both have one address and one cookie.
const config: NextConfig = {
  output: 'export',
  trailingSlash: true,
  basePath: process.env.NEXT_PUBLIC_BASE_PATH ?? '', // the demo lives below the name of the repository
  reactStrictMode: true,
  turbopack: { root: import.meta.dirname },
}

export default config
