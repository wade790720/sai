import { describe, expect, it } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import { createElement } from 'react'
import { MemoryRouter } from 'react-router-dom'
import { existsSync } from 'node:fs'
import bundleJson from '../../generated/docs.bundle.json'
import type { DocsBundle } from './types'
import { atlasModelViews, atlasProcess, atlasSystems, journeys } from './atlasData'
import { acceptanceText, atlasCapabilityHref, processLens, roadmapNodes, stateEvidence, visibleCapability } from './atlasModel'
import { ArchitectureAtlas } from './ArchitectureAtlas'
import { isRoadmapV2 } from '../dev-docs/roadmapMap'

const bundle = bundleJson as DocsBundle
describe('Atlas canonical projection', () => {
  it('resolves every capability, handbook page and evidence path without a parallel progress database', () => {
    const ids = new Set(roadmapNodes(bundle).map(n=>n.id))
    expect(new Set(atlasSystems.map(s=>s.id)).size).toBe(9)
    expect(atlasSystems.flatMap(s=>s.guards)).toHaveLength(27)
    for(const s of atlasSystems) {
      expect(s).not.toHaveProperty('status'); expect(s).not.toHaveProperty('acceptance')
      for(const id of s.capabilities) expect(ids.has(id),id).toBe(true)
      for(const page of s.pages) expect(bundle.handbook?.pages[page],page).toBeTruthy()
      for(const path of [...s.code,...s.guards.flatMap(g=>g.evidence)]) expect(existsSync(new URL('../../../../'+path,import.meta.url)),path).toBe(true)
    }
    expect(journeys).toHaveLength(5)
    for(const j of journeys) for(const id of j.capabilities) expect(ids.has(id),id).toBe(true)
    for(const item of [...atlasProcess,...atlasModelViews]) for(const id of item.capabilities) expect(ids.has(id),id).toBe(true)
  })
  it('responds to canonical progress changes and keeps pending acceptance in Gaps', () => {
    const changed=structuredClone(bundle)
    if(!isRoadmapV2(changed.roadmap)) throw new Error('Roadmap missing')
    const node=changed.roadmap.nodes.find(n=>n.id==='hypothesis-contract')!
    node.status='planned'
    expect(visibleCapability(changed,node,'current')).toBe(false)
    node.status='shipped'; node.acceptance='owner_pending'
    expect(visibleCapability(changed,node,'current')).toBe(true)
    expect(visibleCapability(changed,node,'gaps')).toBe(true)
    expect(acceptanceText(node)[1]).toContain('pending')
  })
  it('never promotes verified engineering evidence or independent review to Owner acceptance', () => {
    const node=roadmapNodes(bundle).find(n=>n.id==='model-chain')!
    expect(stateEvidence(bundle,node).length).toBeGreaterThan(0)
    expect(acceptanceText(node)[1]).toContain('not inferred')
    expect(acceptanceText({...node,acceptance:undefined})[1]).toContain('not separately recorded')
  })
  it('keeps Legacy out of Current even when an old progress row says shipped', () => {
    const node={id:'legacy-fixture',title:'legacy',layer:'platform',status:'shipped' as const,state_key:'systems.atlas-test-legacy'}
    const changed=structuredClone(bundle);changed.state.systems['atlas-test-legacy']={status:'legacy'}
    expect(visibleCapability(changed,node,'current')).toBe(false)
    expect(visibleCapability(changed,node,'ideal')).toBe(true)
  })
  it('keeps process narrative lenses separate from pending product acceptance and follows canonical implementation changes', () => {
    const changed=structuredClone(bundle)
    if(!isRoadmapV2(changed.roadmap))throw Error('Roadmap missing')
    const node=changed.roadmap.nodes.find(n=>n.id==='hypothesis-contract')!
    node.status='in_progress'
    expect(processLens(changed,[node.id],'design')).toBe('design')
    expect(processLens(changed,[node.id],'future')).toBe('future')
    node.status='shipped';node.state_key=undefined;node.acceptance='owner_pending'
    expect(processLens(changed,[node.id],'design')).toBe('current')
    expect(acceptanceText(node)[1]).toContain('pending')
    node.state_key='systems.atlas-test-legacy';changed.state.systems['atlas-test-legacy']={status:'legacy'}
    expect(processLens(changed,[node.id],'foundation')).toBe('unrecorded')
  })
  it('keeps upper-case canonical incomplete states in Gaps and handles missing records honestly', () => {
    const node={id:'incomplete-fixture',title:'incomplete',layer:'self',status:'shipped' as const,state_key:'systems.atlas-test-incomplete'}
    const changed=structuredClone(bundle);changed.state.systems['atlas-test-incomplete']={status:'NOT_IMPLEMENTED'}
    expect(visibleCapability(changed,node,'gaps')).toBe(true)
    delete changed.state.systems['atlas-test-incomplete']
    expect(stateEvidence(changed,node)[0].status).toBe('unrecorded')
  })
  for(const english of [false,true]) it(`renders the native overview in ${english?'English':'Chinese'} and supports future capability deep links`, () => {
    const render=(entry:string)=>renderToStaticMarkup(createElement(MemoryRouter,{initialEntries:[entry]},createElement(ArchitectureAtlas,{bundle,english})))
    const html=render('/docs/handbook/architecture-atlas')
    expect(html).toContain('data-testid="architecture-atlas"')
    expect(html).not.toContain('class="atlas-modes"')
    expect(html.match(/data-atlas-link=/g)).toHaveLength(9)
    expect(html.match(/data-atlas-model=/g)).toHaveLength(4)
    expect(html).toContain(english?'Preserve originals and provenance':'保存原件與出處')
    const allSelf=render('/docs/handbook/architecture-atlas#atlas.self')
    expect(allSelf).toContain('id="capability-hypothesis-contract"')
    const world=render('/docs/handbook/architecture-atlas#atlas.model.world')
    expect(world).toContain(english?'no complete Roadmap node':'尚無完整 Roadmap 能力節點')
    expect(world).toContain('data-atlas-model-detail="atlas.model.world"')
    const detail=render(atlasCapabilityHref('hypothesis-contract'))
    expect(detail).toContain('id="capability-hypothesis-contract"')
    expect(detail).toContain(english?'Owner product acceptance: not separately recorded':'Owner 產品驗收：未另列')
  })
})
