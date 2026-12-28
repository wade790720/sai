import { renderToStaticMarkup } from 'react-dom/server'
import { beforeAll, expect, it } from 'vitest'
import i18n from '../../../i18n'
import { AttachmentTray } from './AttachmentTray'
import type { AnswerRoute, EgressRoute } from './model'
import type { AttachmentsApi } from './useAttachments'

beforeAll(async () => { await i18n.changeLanguage('zh-TW') })

const custom = { provider: 'local_openai_compatible', model: 'llava', egress_host: 'h' }
const tray = (route: EgressRoute, answerRoute: AnswerRoute) => renderToStaticMarkup(<AttachmentTray api={{
  chips: [{ key: 'a', name: 'a.png', status: 'uploaded', family: 'image' }], previews: {}, routes: [route], approved: [], answerRoute,
  isApproved: () => false, setApproved: () => undefined,
} as unknown as AttachmentsApi} />)

it.each([
  [true, '同意送到 llava（本機）（h） · 要交給本機的模型'], [false, '同意送到 llava（h） · 要送出這台電腦'], [undefined, '同意送到 llava（h） · 要送出這台電腦'],
])('an image service, local %s, says %s', (local, line) => {
  expect(tray({ ...custom, local }, { ...custom, local, external: !local })).toContain(line)
})

it('says that the recognised text can leave after a local model does not answer', () => {
  const route = { ...custom, local: true }
  expect(tray(route, { ...route, external: true })).toContain('它沒有回答時會改用其他服務')
  expect(tray(route, { ...route, external: false })).not.toContain('其他服務')
})
