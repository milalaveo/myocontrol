import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { RegistryFilter } from '../types/cloud'
import RegistryFilters from './RegistryFilters'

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
    render(<RegistryFilters filters={filters} values={{}} onChange={vi.fn()} onClear={vi.fn()} />)
    const button = screen.getByRole('button', { name: 'Filter table' })
    expect(button).toHaveAttribute('aria-expanded', 'false')
    expect(screen.getByLabelText('Experiment status')).not.toBeVisible()
    button.focus()
    await user.keyboard('{Enter}')
    expect(button).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByLabelText('Experiment status')).toBeVisible()
    await user.click(button)
    expect(screen.getByLabelText('Experiment status')).not.toBeVisible()
  })
  it('uses the registry declarations and emits the changed field, including reset', async () => {
    const change = vi.fn()
    const user = userEvent.setup()
    render(
      <RegistryFilters
        filters={filters}
        values={{ status: 'failed' }}
        onChange={change}
        onClear={vi.fn()}
      />,
    )
    expect(screen.getByLabelText('Experiment status')).toHaveValue('failed')
    await user.selectOptions(screen.getByLabelText('Model family'), 'lda')
    expect(change).toHaveBeenLastCalledWith('family', 'lda')
    await user.selectOptions(screen.getByLabelText('Experiment status'), '')
    expect(change).toHaveBeenLastCalledWith('status', '')
  })

  it('keeps a clear action available when filters have no matching records', async () => {
    const clear = vi.fn()
    const user = userEvent.setup()
    render(
      <RegistryFilters
        filters={filters}
        values={{ status: 'failed' }}
        onChange={vi.fn()}
        onClear={clear}
      />,
    )
    await user.click(screen.getByRole('button', { name: 'Clear filters' }))
    expect(clear).toHaveBeenCalledOnce()
  })

  it('does not add an empty panel to a registry without filters', () => {
    const { container } = render(
      <RegistryFilters filters={[]} values={{}} onChange={vi.fn()} onClear={vi.fn()} />,
    )
    expect(container).toBeEmptyDOMElement()
  })
})
