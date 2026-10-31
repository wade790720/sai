import { describe, expect, it } from 'vitest'
import { activationRunIds, busyPhase, changedRoutes, intakeProgress, pendingFolders, pickedPath, triageRows, type Collection } from './model'

const col = (over: Partial<Collection> = {}): Collection => ({
  id: 'col_x', name: 'drop', status: 'INVENTORIED', file_count: 4,
  items: [
    { path: 'Books/a.html', folder: 'Books', kind: 'html', status: 'STAGED', route: 'knowledge', route_proposed: 'knowledge' },
    { path: 'plan.html', folder: '', kind: 'html', status: 'STAGED', route: 'personal', route_proposed: 'personal' },
    { path: 'Books/img/c0.jpg', folder: 'Books', kind: 'jpg', status: 'FIGURE' },
    { path: 'style/s.jpg', folder: 'style', kind: 'jpg', status: 'IMAGE', route: 'personal', route_proposed: 'personal' },
  ],
  summary: {
    files: 4, readable: 2, unreadable: {}, unsupported: {}, figures: 1, personal: ['plan.html', 'style/s.jpg'], problems: [], activated: 0,
    folders: [
      { name: '', files: 1, readable: 1, knowledge: 0, activated: 0, unreadable: 0, figures: 0, topics: [] },
      { name: 'Books', files: 2, readable: 1, knowledge: 1, activated: 0, unreadable: 0, figures: 1, topics: ['Books'] },
    ],
  },
  ...over,
})

describe('collection model', () => {
  it('keeps the path inside the drop', () => {
    const f = new File(['x'], 'a.html')
    expect(pickedPath(f)).toBe('a.html')
    expect(pickedPath(f, '/drop/Books/a.html')).toBe('drop/Books/a.html')
    Object.defineProperty(f, 'webkitRelativePath', { value: 'drop\\Books\\a.html' })
    expect(pickedPath(f)).toBe('drop/Books/a.html')
  })

  it('lists Personal Context proposals first and never figures', () => {
    expect(triageRows(col()).map((i) => i.path)).toEqual(['plan.html', 'style/s.jpg', 'Books/a.html'])
  })

  it('sends only the routes the Owner changed', () => {
    expect(changedRoutes(col(), { 'plan.html': 'personal', 'Books/a.html': 'personal', 'Books/img/c0.jpg': 'personal' }))
      .toEqual({ 'Books/a.html': 'personal' })
  })

  it('offers activation only for folders with Knowledge left to activate', () => {
    expect(pendingFolders(col()).map((f) => f.name)).toEqual(['Books'])
  })

  it('counts the four states of one drop', () => {
    const mixed = col({
      items: [
        { path: 'a.html', folder: '', kind: 'html', status: 'STAGED', route: 'knowledge', activated: true },
        { path: 'b.txt', folder: '', kind: 'txt', status: 'STAGED', route: 'knowledge' },
        { path: 'plan.html', folder: '', kind: 'html', status: 'STAGED', route: 'personal', route_proposed: 'personal', signals: ['name_plan'] },
        { path: 'scan.pdf', folder: '', kind: 'pdf', status: 'UNREADABLE', reason: 'pdf_no_text_layer' },
      ],
    })
    expect(intakeProgress(mixed)).toEqual({ staged: 1, shelved: 1, waiting: 1, unreadable: 1 })
    expect(intakeProgress(col({ status: 'CONFIRMED' })).waiting).toBe(0)
  })

  it('shows work on the orb only while busy', () => {
    expect(['uploading', 'inventory', 'confirming', 'activating'].every((p) => busyPhase(p as never))).toBe(true)
    expect(busyPhase('ready') || busyPhase('idle') || busyPhase('failed')).toBe(false)
  })

  it('names the staged runs an Activate press would grow from', () => {
    const c = col({
      items: [
        { path: 'Books/a.html', folder: 'Books', kind: 'html', status: 'STAGED', route: 'knowledge', run_id: 'run_a' },
        { path: 'Books/b.html', folder: 'Books', kind: 'html', status: 'STAGED', route: 'knowledge', run_id: 'run_b', activated: true },
        { path: 'Course/c.html', folder: 'Course', kind: 'html', status: 'STAGED', route: 'knowledge', run_id: 'run_c' },
        { path: 'plan.html', folder: '', kind: 'html', status: 'STAGED', route: 'personal', run_id: 'run_p' },
        { path: 'Books/img/c0.jpg', folder: 'Books', kind: 'jpg', status: 'FIGURE' },
      ],
    })
    expect(activationRunIds(c)).toEqual(['run_a', 'run_c'])
    expect(activationRunIds(c, 'Books')).toEqual(['run_a'])
    expect(activationRunIds(c, 'Nowhere')).toEqual([])
  })
})
