import { Tooltip } from '@carbon/react'
import { Information } from '@carbon/icons-react'

export default function HelpTip({ label, children }: { label: string; children: string }) {
  return (
    <Tooltip description={children} align="bottom" closeOnActivation={false}>
      <button type="button" className="workflow-help" aria-label={label}>
        <Information size={16} />
      </button>
    </Tooltip>
  )
}
