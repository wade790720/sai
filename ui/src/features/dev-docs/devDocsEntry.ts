/** Read-only development documentation can render without mounting runtime-backed Home hooks. */
export function isReadOnlyDocsEntry(dev: boolean, sandbox: boolean, view: string | null, video: boolean, runtimeFrameActive = false) {
  return dev && !sandbox && view === 'docs' && !video && !runtimeFrameActive
}
