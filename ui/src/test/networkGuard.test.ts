import net from 'node:net'
import { expect, it } from 'vitest'
import { unmocked } from './setup'

it('refuses an unmocked fetch with its URL and opens no connection', async () => {
  let connections = 0
  const server = net.createServer((socket) => { connections++; socket.destroy() })
  await new Promise<void>((r) => server.listen(0, '127.0.0.1', r))
  const url = `http://127.0.0.1:${(server.address() as net.AddressInfo).port}/v1/data/erase`
  await expect(fetch(url)).rejects.toThrow(`unmocked network request in a test: fetch ${url}`)
  expect(unmocked.splice(0)).toEqual([`unmocked network request in a test: fetch ${url}`])
  await new Promise((r) => server.close(r))
  expect(connections).toBe(0)
})
