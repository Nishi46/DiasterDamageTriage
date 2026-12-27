import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useReducer } from 'react'
import { describe, expect, it, vi } from 'vitest'
import {
  LIMITS,
  fieldErrors,
  formReducer,
  initialForm,
  valuesFrom,
  type FormField,
  type FormValues,
} from '../../lib/workOrderForm'
import { CREW_OPTIONS, makeWorkOrder } from '../../test/workOrderFixtures'
import type { WorkOrder } from '../../types/workOrder'
import { WorkOrderForm } from './WorkOrderForm'

function Harness({ order = {}, onChange }: { order?: Partial<WorkOrder>; onChange?: (field: FormField) => void }) {
  const built = makeWorkOrder(order)
  const [state, dispatch] = useReducer(formReducer, initialForm(valuesFrom(built)))
  return (
    <>
      <WorkOrderForm
        state={state}
        errors={fieldErrors(state.current)}
        editedFields={built.editedFields}
        crewOptions={CREW_OPTIONS}
        descriptionSource={built.descriptionSource}
        onChange={(field, value) => {
          dispatch({ type: 'edit', field, value })
          onChange?.(field)
        }}
      />
      <button type="button" onClick={() => dispatch({ type: 'server', values: state.current as FormValues })}>
        Pretend save
      </button>
    </>
  )
}

describe('WorkOrderForm', () => {
  it('labels every field and fills it from the order', () => {
    render(<Harness />)
    expect(screen.getByRole('textbox', { name: 'Title' })).toHaveValue(
      'Fallen tree — Main St near the school (3 reports)',
    )
    expect(screen.getByRole('textbox', { name: 'Description' })).toHaveAttribute('rows', '6')
    expect(screen.getByRole('textbox', { name: 'Location note' })).toHaveValue('Main St near the school')
    expect(screen.getByRole('combobox', { name: 'Crew' })).toHaveValue('tree_crew')
    expect(screen.getByRole('option', { name: 'Utility liaison' })).toBeInTheDocument()
    expect(screen.getByRole('list', { name: 'Equipment' })).toBeInTheDocument()
    expect(screen.getByRole('list', { name: 'Safety notes' })).toBeInTheDocument()
    expect(screen.getByRole('textbox', { name: 'Notes for the crew (optional)' })).toHaveValue('')
  })

  it('shows counters for each text field', () => {
    render(<Harness />)
    expect(screen.getByText(`49 / ${LIMITS.title}`)).toBeInTheDocument()
    expect(screen.getByText(`0 / ${LIMITS.dispatcherNotes}`)).toBeInTheDocument()
  })

  it('announces a counter politely only within 50 characters of the limit', async () => {
    const user = userEvent.setup()
    render(<Harness order={{ title: 'x'.repeat(LIMITS.title - 51) }} />)
    const counter = screen.getByText(`${LIMITS.title - 51} / ${LIMITS.title}`)
    expect(counter).toHaveAttribute('aria-live', 'off')
    await user.type(screen.getByRole('textbox', { name: 'Title' }), 'y')
    expect(screen.getByText(`${LIMITS.title - 50} / ${LIMITS.title}`)).toHaveAttribute('aria-live', 'polite')
  })

  it.each([
    ['Title', LIMITS.title, 'Keep it to 120 characters or fewer.'],
    ['Description', LIMITS.description, 'Keep it to 2000 characters or fewer.'],
    ['Location note', LIMITS.locationNote, 'Keep it to 300 characters or fewer.'],
    ['Notes for the crew (optional)', LIMITS.dispatcherNotes, 'Keep it to 1000 characters or fewer.'],
  ])('%s over its limit: inline error and aria-invalid', async (name, limit, message) => {
    const user = userEvent.setup()
    render(<Harness order={{ title: 'T', description: 'D', locationNote: '', dispatcherNotes: '' }} />)
    const field = screen.getByRole('textbox', { name })
    await user.clear(field)
    await user.click(field)
    await user.paste('x'.repeat(limit + 1))

    expect(field).toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByText(message)).toBeInTheDocument()
    expect(field).toHaveAccessibleDescription(expect.stringContaining(message))
  })

  it('an emptied title asks for one', async () => {
    const user = userEvent.setup()
    render(<Harness />)
    await user.clear(screen.getByRole('textbox', { name: 'Title' }))
    expect(screen.getByText('Give the order a title.')).toBeInTheDocument()
  })

  it('marks a changed field "Not saved yet" until it is saved', async () => {
    const user = userEvent.setup()
    render(<Harness />)
    expect(screen.queryByText('Not saved yet')).not.toBeInTheDocument()

    await user.type(screen.getByRole('textbox', { name: 'Location note' }), ', east lane')
    expect(screen.getAllByText('Not saved yet')).toHaveLength(1)
    expect(screen.getByRole('textbox', { name: 'Location note' }).closest('[data-unsaved]')).not.toBeNull()

    await user.click(screen.getByRole('button', { name: 'Pretend save' }))
    expect(screen.queryByText('Not saved yet')).not.toBeInTheDocument()
  })

  it('marks list and select changes too', async () => {
    const user = userEvent.setup()
    render(<Harness />)
    await user.selectOptions(screen.getByRole('combobox', { name: 'Crew' }), 'road_crew')
    await user.click(screen.getByRole('button', { name: "Remove 'Cones'" }))
    expect(screen.getAllByText('Not saved yet')).toHaveLength(2)
  })

  it('shows "Edited" chips for server-edited fields, described to screen readers', () => {
    render(<Harness order={{ editedFields: ['location_note', 'equipment'] }} />)
    expect(screen.getAllByText('Edited')).toHaveLength(2)
    expect(screen.getByRole('textbox', { name: 'Location note' })).toHaveAccessibleDescription(
      expect.stringContaining('You changed this. Refreshing the draft keeps your version.'),
    )
  })

  it('shows the source badge, with "· edited" once the description changes', async () => {
    const user = userEvent.setup()
    render(<Harness />)
    expect(screen.getByText('AI-drafted — check before approving')).toBeInTheDocument()
    await user.type(screen.getByRole('textbox', { name: 'Description' }), ' More.')
    expect(screen.getByText('AI-drafted — check before approving · edited')).toBeInTheDocument()
  })

  it('reports each change by field', async () => {
    const user = userEvent.setup()
    const onChange = vi.fn()
    render(<Harness onChange={onChange} />)
    await user.type(screen.getByRole('textbox', { name: 'Notes for the crew (optional)' }), 'x')
    expect(onChange).toHaveBeenCalledWith('dispatcherNotes')
  })
})
