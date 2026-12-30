// Examples for process_killed_by_name.yaml. `semgrep --test .semgrep` reads the marks; nothing runs this file.
import { execSync, spawnSync } from 'node:child_process'

export function stopEveryNode() {
  // ruleid: process-killed-by-name
  spawnSync('taskkill', ['/F', '/IM', 'node.exe'], { windowsHide: true })
  // ruleid: process-killed-by-name
  spawnSync('taskkill', ['-F', '-IM', 'node.exe'], { windowsHide: true })
  // ruleid: process-killed-by-name
  spawnSync('pkill', ['-f', 'vite'])
  // ruleid: process-killed-by-name
  execSync('taskkill /F /IM node.exe', { windowsHide: true })
  // ruleid: process-killed-by-name
  spawnSync('powershell', ['-Command', 'Stop-Process -Name node -Force'], { windowsHide: true })
}

export function stopTheChild(pid: number) {
  // ok: process-killed-by-name
  spawnSync('taskkill', ['/PID', String(pid), '/T', '/F'], { windowsHide: true })
  // ok: process-killed-by-name
  spawnSync('pkill', ['-P', String(pid)])
  // ok: process-killed-by-name
  console.log('Never run taskkill /IM node.exe; stop the PID you started.')
}
