export function isReadOnlyDocsEntry(dev: boolean, sandbox: boolean, view: string | null, video: boolean, runtimeFrameActive = false) {
  return dev && !sandbox && view === 'docs' && !video && !runtimeFrameActive
}
