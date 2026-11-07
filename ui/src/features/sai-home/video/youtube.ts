/**
 * The official YouTube IFrame Player API (SPEC capture_surface.video_page, G2).
 * The script loads only when a video page opens, never elsewhere. The player
 * itself comes from www.youtube-nocookie.com. Sai never downloads the video,
 * never hides ads and never rebuilds the player.
 */

export interface YTPlayer {
  getCurrentTime(): number
  getDuration(): number
  getPlayerState(): number
  /** Not in the documented API, but every player has it; a missing one means no title. */
  getVideoData?(): { title?: string }
  seekTo(seconds: number, allowSeekAhead: boolean): void
  destroy(): void
}
export interface YTEvent { data: number; target: YTPlayer }
interface YTNamespace {
  Player: new (el: HTMLElement, opts: {
    host: string
    videoId: string
    width?: string
    height?: string
    playerVars: Record<string, string | number>
    events: { onReady?: (e: YTEvent) => void; onStateChange?: (e: YTEvent) => void; onError?: (e: YTEvent) => void }
  }) => YTPlayer
}
declare global {
  interface Window { YT?: YTNamespace; onYouTubeIframeAPIReady?: () => void }
}

export const API_SRC = 'https://www.youtube.com/iframe_api'
export const PLAYER_HOST = 'https://www.youtube-nocookie.com'
/** YT.PlayerState.PLAYING */
export const PLAYING = 1

let loading: Promise<YTNamespace> | null = null

/** Loads the API once. A failure (blocked, offline, timeout) rejects and lets the next page try again. */
export function loadYouTubeApi(timeoutMs = 15_000): Promise<YTNamespace> {
  if (window.YT?.Player) return Promise.resolve(window.YT)
  loading ??= new Promise<YTNamespace>((resolve, reject) => {
    const fail = () => { loading = null; script.remove(); reject(new Error('youtube api unavailable')) }
    const timer = window.setTimeout(fail, timeoutMs)
    const prev = window.onYouTubeIframeAPIReady
    window.onYouTubeIframeAPIReady = () => {
      prev?.()
      window.clearTimeout(timer)
      if (window.YT?.Player) resolve(window.YT)
      else fail()
    }
    const script = document.createElement('script')
    script.src = API_SRC
    script.async = true
    script.onerror = () => { window.clearTimeout(timer); fail() }
    document.head.appendChild(script)
  })
  return loading
}
