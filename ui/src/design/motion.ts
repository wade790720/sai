export const motionFast = { duration: 0.2, ease: [0.22, 1, 0.36, 1] as const }
export const motionBase = { duration: 0.28, ease: [0.22, 1, 0.36, 1] as const }
export const motionSlow = { duration: 0.48, ease: [0.22, 1, 0.36, 1] as const }
export const motionAmbient = { duration: 4.5, ease: 'easeInOut' as const, repeat: Infinity }

export const fadeSlide = {
  initial: { opacity: 0, y: 8 },
  animate: { opacity: 1, y: 0 },
  exit: { opacity: 0, y: 6 },
  transition: motionBase,
}
