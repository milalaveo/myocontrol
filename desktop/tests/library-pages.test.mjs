import assert from 'node:assert/strict'
import test from 'node:test'
import { readLibraryPages } from '../src/library-pages.ts'

test('saved recording selection includes entries beyond the former 200-row boundary', async () => {
  const records = Array.from({ length: 253 }, (_, index) => ({ id: `recording-${index}` }))
  const offsets = []
  globalThis.window = {
    myocontrol: {
      request: async (method, { offset, limit }) => {
        assert.equal(method, 'recording_page')
        offsets.push(offset)
        return {
          items: records.slice(offset, offset + limit),
          total: records.length,
          next_offset: offset + limit < records.length ? offset + limit : null,
        }
      },
    },
  }
  const library = await readLibraryPages('recording_page')
  assert.equal(library.find((record) => record.id === 'recording-252')?.id, 'recording-252')
  assert.deepEqual(offsets, [0, 200])
})

test('broken pagination fails visibly rather than looping indefinitely', async () => {
  globalThis.window = {
    myocontrol: { request: async () => ({ items: [], total: 5, next_offset: 0 }) },
  }
  await assert.rejects(
    readLibraryPages('research_page', { collection: 'models' }),
    /invalid next page/,
  )
})
