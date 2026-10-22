/**
 * Deterministic "why is this here?" text — WORLD-001D.
 *
 * Generated from structured provenance already on the object (origin_mix,
 * observation_count, independence_groups, explicit flags). Never calls a
 * model to explain metadata — the ticket's own explicit instruction, and
 * consistent with KNOWLEDGE-TRUST-001's discipline that presentation never
 * invents claims the data doesn't support.
 */
import type { DomainCandidateView, DomainPlacementView, SelfItemView } from '../../lib/runtimeApi'

export function selfOriginLabel(origin: string): string {
  return origin === 'DECLARED' ? '你說過的' : 'Sai 推測的'
}

export function selfWhyText(item: SelfItemView): string {
  return item.origin === 'DECLARED'
    ? '你在對話中直接這麼說。'
    : item.needs_reconfirmation
      ? 'Sai 推測的內容，之前的確認紀錄對不上目前的內容；再確認一次之前，不會用在回答中。'
      : item.lifecycle === 'CONFIRMED'
      ? 'Sai 從對話內容推測，你已確認，會用在相關回答中。'
      : item.supersedes
        ? 'Sai 推測的內容修改過，尚未經過你確認；確認前不會用在回答中。'
        : 'Sai 從對話內容推測，尚未經過你確認。'
}

export function domainStatusLabel(lifecycle: string): string {
  if (lifecycle === 'CONFIRMED') return '已確認'
  if (lifecycle === 'REJECTED') return '已拒絕'
  return '形成中'
}

export function domainWhyText(d: DomainCandidateView): string {
  const parts: string[] = []
  if (d.explicit_user_named) {
    parts.push('你明確提到這是你關注的領域')
  }
  if (d.independence_groups.length >= 2) {
    parts.push(`來自 ${d.independence_groups.length} 個不同的來源`)
  } else if (d.observation_count > 1) {
    parts.push(`在 ${d.observation_count} 次不同對話中出現`)
  } else if (!d.explicit_user_named) {
    parts.push('目前只有一次觀察，仍在累積中')
  }
  if (parts.length === 0) parts.push('剛開始形成')
  return parts.join('，') + '。'
}

export function placementWhyText(p: DomainPlacementView, domainLabel: string): string {
  if (p.explicit) {
    return `你手動把這個概念放進「${domainLabel}」。`
  }
  if (p.origin_mix.SOURCE_GROUNDED_SIGNAL) {
    return `這個概念與「${domainLabel}」都來自同一份已啟用來源。`
  }
  return `這個概念與「${domainLabel}」在同一次對話中形成，因此先暫時放在這裡。`
}

export function unassignedText(): string {
  return '尚未歸入任何領域 — Sai 還沒看到足夠證據，這是正常狀態，不代表分類失敗。'
}
