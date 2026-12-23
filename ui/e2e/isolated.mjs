import { spawnSync } from 'node:child_process'
import fs from 'node:fs'

export const OWNER_PORTS = new Set([8787, 5173])

export function pidAlive(pid) {
  try {
    process.kill(pid, 0)
    return true
  } catch (err) {
    return err.code === 'EPERM'
  }
}

const win32 = process.platform === 'win32'
// windowsHide: a caller without a console, such as the waiting cleanup, would open a console window per call.
const ask = (pid, fields) => spawnSync('powershell', ['-NoProfile', '-Command', `Get-CimInstance Win32_Process -Filter "ProcessId=${Number(pid)}" | ForEach-Object { ${fields} }`], { encoding: 'utf8', windowsHide: true }).stdout?.trim() ?? ''
const proc = (pid, file) => { try { return fs.readFileSync(`/proc/${pid}/${file}`, 'utf8') } catch { return '' } }
// Field n of /proc/<pid>/stat as proc(5) counts them. The name in field 2 may hold spaces, so the count starts after it.
const stat = (pid, n) => proc(pid, 'stat').split(') ').at(-1).split(' ')[n - 3] ?? ''
const parentOf = (pid) => Number(win32 ? ask(pid, '$_.ParentProcessId') : stat(pid, 4)) || 0

// A PID is handed out again, a PID with its start time is not. Both are empty when they cannot be read.
// Never cached: the point is who has the PID now. Linux counts clock ticks since the boot, so the boot id belongs to the start.
export function processOf(pid) {
  if (win32) {
    const [start, ...command] = ask(pid, '$_.CreationDate.ToFileTimeUtc(); $_.CommandLine').split('\r\n')
    return { start, args: (command.join(' ').match(/"[^"]*"|\S+/g) ?? []).map((a) => a.replaceAll('"', '')) }
  }
  const args = proc(pid, 'cmdline').split('\0').filter(Boolean)
  const ticks = stat(pid, 22)
  return { start: ticks && `${ticks}@${proc('sys/kernel/random', 'boot_id').trim()}`, args }
}

export function descendsFrom(pid, ancestor) {
  for (let i = 0; i < 8 && pid; i++, pid = parentOf(pid)) if (pid === ancestor) return true
  return false
}
