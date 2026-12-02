import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { RegistryFilter } from '../types/cloud'
import RegistryFilters from './RegistryFilters'

// Floating positioning requires layout; browser tests cover viewport alignment.
vi.mock('@carbon/react', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@carbon/react')>()
  return {
    ...actual,
    Popover: (props: React.ComponentProps<typeof actual.Popover>) => (
      <actual.Popover {...props} autoAlign={false} />
    ),
  }
})

const filters: RegistryFilter[] = [
  {
    key: 'status',
    label: 'Experiment status',
    allLabel: 'All statuses',
    description: 'All records',
    options: [{ value: 'failed', label: 'Failed' }],
  },
  {
    key: 'family',
    label: 'Model family',
    allLabel: 'All families',
    description: 'Declared by the registry',
    options: [{ value: 'lda', label: 'LDA' }],
  },
]

describe('RegistryFilters', () => {
  it('opens the native toolbar filter with keyboard and exposes its panel', async () => {
    const user = userEvent.setup()
    render(<RegistryFilters filters={filters} values={{}} onApply={vi.fn()} onClear={vi.fn()} />)
    const button = screen.getByRole('button', { name: 'Filter table' })
    expect(button).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    button.focus()
    await user.keyboard('{Enter}')
    expect(button).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByLabelText('Experiment status')).toBeVisible()
    await user.click(button)
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })
  it('uses the registry declarations and emits the changed field, including reset', async () => {
    const change = vi.fn()
    const user = userEvent.setup()
    render(
      <RegistryFilters
        filters={filters}
        values={{ status: 'failed' }}
        onApply={change}
        onClear={vi.fn()}
      />,
    )
    await user.click(screen.getByRole('button', { name: 'Filter table' }))
    expect(screen.getByLabelText('Experiment status')).toHaveValue('failed')
    await user.selectOptions(screen.getByLabelText('Model family'), 'lda')
    expect(change).not.toHaveBeenCalled()
    await user.selectOptions(screen.getByLabelText('Experiment status'), '')
    await user.click(screen.getByRole('button', { name: 'Apply filter' }))
    expect(change).toHaveBeenLastCalledWith({ status: '', family: 'lda' })
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Filter table' })).toHaveFocus()
  })

  it('keeps a clear action available when filters have no matching records', async () => {
    const clear = vi.fn()
    const user = userEvent.setup()
    render(
      <RegistryFilters
        filters={filters}
        values={{ status: 'failed' }}
        onApply={vi.fn()}
        onClear={clear}
      />,
    )
    await user.click(screen.getByRole('button', { name: 'Filter table' }))
    await user.click(screen.getByRole('button', { name: 'Reset filters' }))
    expect(clear).toHaveBeenCalledOnce()
  })

  it('does not add an empty panel to a registry without filters', () => {
    const { container } = render(
      <RegistryFilters filters={[]} values={{}} onApply={vi.fn()} onClear={vi.fn()} />,
    )
    expect(container).toBeEmptyDOMElement()
  })
})
