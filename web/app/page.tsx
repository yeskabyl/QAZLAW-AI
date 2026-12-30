import { Ask } from '@/components/ask'
import { Earlier } from '@/components/earlier'
import { Examples } from '@/components/examples'
import { IS_DEMO } from '@/lib/demo'

export default function Page() {
  if (IS_DEMO) return <Examples />
  return (
    <>
      <Ask />
      <Earlier />
    </>
  )
}
