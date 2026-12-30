import { Contracts } from '@/components/contracts'
import { Missing } from '@/components/missing'
import { IS_DEMO } from '@/lib/demo'

export default IS_DEMO ? Missing : Contracts // nothing can be uploaded without a server
