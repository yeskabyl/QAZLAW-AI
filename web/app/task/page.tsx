import { Suspense } from 'react'
import { Task } from '@/components/task'

export default function Page() {
  return (
    <Suspense>
      <Task />
    </Suspense>
  )
}
