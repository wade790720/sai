"""AUDIT-CORR-001-E — F01 frontend send-loop / reasoning-state lifecycle.

AUDIT-CORR-001-D added a conversation generation so an abandoned response
could not be written into a new blank conversation. It then broke the ordinary
send loop, deterministically and with no race involved:

    blank conversation        -> owned.threadId = null
    backend creates thread A  -> screen adopts A
    finally compares owned.threadId (null) with current (A)
                              -> "thread-changed" -> setReasoning(false) skipped
                              -> composer disabled forever after the first reply

The D tests could not catch this: they exercised dispositionFor() in isolation
and grepped SaiHome.tsx for structure. Neither runs a request lifecycle.

So the lifecycle itself is now a class that SaiHome holds and routes every
ownership decision through, and these tests drive THAT class — the same code
the component runs, not a transcription of it. The one thing still asserted
structurally is that SaiHome really delegates to it.

Nothing here touches real Sai user data or calls a provider: it is pure
TypeScript executed under node, transpiled with the TypeScript already pinned
in ui/node_modules.
"""

from __future__ import annotations

import subprocess
import textwrap
from pathlib import Path

import pytest

from sai.paths import get_sai_root

_UI = get_sai_root() / "ui"
_LIFECYCLE_TS = _UI / "src" / "features" / "home" / "conversationOwnership.ts"
_SAI_HOME = _UI / "src" / "features" / "home" / "SaiHome.tsx"
# V4-M1: SaiHome's conversation logic moved unchanged into useConversation.ts.
_USE_CONVERSATION = _UI / "src" / "features" / "home" / "useConversation.ts"

# The harness drives ConversationLifecycle through the exact call sequence
# SaiHome makes, and models only the React state the component would set
# (reasoning / threadId / messages / title). Every ownership decision is the
# production object's.
_HARNESS = r"""
const fs = require('fs');
const path = require('path');
const ts = require(process.argv[2]);

const js = ts.transpileModule(fs.readFileSync(process.argv[3], 'utf8'), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
}).outputText;
const out = path.join(process.argv[4], 'lifecycle.cjs');
fs.writeFileSync(out, js, 'utf8');
const { ConversationLifecycle, dispositionFor } = require(out);

const failures = [];
function check(name, ok, detail) {
  if (!ok) failures.push(name + (detail !== undefined ? '  -- ' + detail : ''));
}

/* A screen: the React state SaiHome keeps, driven through the production
 * lifecycle exactly as the component does. */
function makeScreen() {
  const lifecycle = new ConversationLifecycle();
  const s = {
    lifecycle,
    reasoning: false,
    threadId: null,
    title: '',
    messages: [],
    // SaiHome.submit()
    submit(text) {
      // A rejected send still answers resolve(), so a broken send loop is
      // reported as the named check that failed rather than a TypeError.
      if (!text || s.reasoning)
        return { accepted: false, reason: 'composer disabled', resolve: () => 'not-sent' };
      s.reasoning = true;
      s.messages.push({ role: 'USER', content: text, pending: true });
      let owned = s.lifecycle.beginRequest();
      return {
        accepted: true,
        // the await resolving later
        resolve(result) {
          try {
            if (!s.lifecycle.owns(owned)) return 'discarded';
            if (result.thread && result.thread.id) {
              owned = s.lifecycle.adopt(owned, result.thread.id);
              s.threadId = result.thread.id;
              s.title = result.thread.title || '';
            }
            s.messages = s.messages.map((m) => ({ ...m, pending: false }));
            s.messages.push({ role: 'ASSISTANT', content: result.text });
            return 'applied';
          } finally {
            if (s.lifecycle.settle(owned)) s.reasoning = false;
          }
        },
      };
    },
    // SaiHome.startNewThread()
    startNewThread() {
      s.lifecycle.switchTo(null);
      s.reasoning = false;
      s.threadId = null;
      s.title = '';
      s.messages = [];
    },
    // SaiHome.openThread()
    openThread(id, detail) {
      s.lifecycle.switchTo(id);
      s.reasoning = false;
      s.threadId = detail.id;
      s.title = detail.title || '';
      s.messages = detail.messages || [];
    },
    // SaiHome.removeThread(), deleting the conversation on screen
    removeCurrentThread() {
      s.lifecycle.switchTo(null);
      s.reasoning = false;
      s.threadId = null;
      s.title = '';
      s.messages = [];
    },
  };
  return s;
}

const consistent = (s, where) =>
  check('INVARIANT reasoning mirrors lifecycle (' + where + ')',
        s.reasoning === s.lifecycle.isReasoning(),
        'reasoning=' + s.reasoning + ' isReasoning=' + s.lifecycle.isReasoning());

/* =================================================================
 * 1. MANDATORY: the actual send loop. send -> reply -> send again.
 * ================================================================= */
{
  const s = makeScreen();
  check('1 blank conversation starts idle', s.reasoning === false && s.threadId === null);

  const first = s.submit('hello sai');
  check('1 first message accepted', first.accepted === true);
  check('1 reasoning while in flight', s.reasoning === true);
  consistent(s, 'in flight');

  const r = first.resolve({ text: 'hi', thread: { id: 'thr_A', title: 'hello sai' } });
  check('1 first reply applied', r === 'applied', r);
  check('1 thread adopted', s.threadId === 'thr_A', String(s.threadId));
  check('1 REASONING CLEARED after first reply', s.reasoning === false,
        'reasoning=' + s.reasoning);
  consistent(s, 'after first reply');
  check('1 transcript has both turns', s.messages.length === 2, JSON.stringify(s.messages));
  check('1 no pending message left', s.messages.every((m) => !m.pending));

  const second = s.submit('second message');
  check('1 SECOND MESSAGE ACCEPTED', second.accepted === true,
        second.accepted ? '' : second.reason);
  const r2 = second.resolve({ text: 'reply 2', thread: { id: 'thr_A', title: 'hello sai' } });
  check('1 second reply applied', r2 === 'applied', r2);
  check('1 reasoning cleared again', s.reasoning === false);

  const third = s.submit('third message');
  check('1 THIRD MESSAGE ACCEPTED', third.accepted === true);
  third.resolve({ text: 'reply 3', thread: { id: 'thr_A', title: 'hello sai' } });
  check('1 conversation still usable', s.reasoning === false && s.messages.length === 6,
        'messages=' + s.messages.length);
}

/* =================================================================
 * 2. MANDATORY: abandoned first message, null -> null.
 * ================================================================= */
{
  const s = makeScreen();
  const first = s.submit('private first message');
  check('2 in flight', s.reasoning === true);

  s.startNewThread();          // the "+" button, before the reply lands
  check('2 new blank conversation is idle', s.reasoning === false);
  check('2 new blank conversation has no thread', s.threadId === null);
  consistent(s, 'after New');

  const r = first.resolve({ text: 'late reply', thread: { id: 'thr_A', title: 'private first message' } });
  check('2 OLD RESPONSE DISCARDED', r === 'discarded', r);
  check('2 does not restore thread A', s.threadId === null, String(s.threadId));
  check('2 does not restore messages', s.messages.length === 0, JSON.stringify(s.messages));
  check('2 does not change title', s.title === '', s.title);
  check('2 does not alter reasoning state', s.reasoning === false);
  consistent(s, 'after late reply');

  // ...and the new blank conversation still works normally.
  const fresh = s.submit('a genuinely new first message');
  check('2 new conversation can still send', fresh.accepted === true);
  const r2 = fresh.resolve({ text: 'ok', thread: { id: 'thr_B', title: 'a genuinely new first message' } });
  check('2 new conversation reply applied', r2 === 'applied', r2);
  check('2 new conversation adopted its own thread', s.threadId === 'thr_B', String(s.threadId));
  check('2 new conversation idle afterwards', s.reasoning === false);
}

/* =================================================================
 * 3. MANDATORY: delete the conversation on screen mid-request.
 * ================================================================= */
{
  const s = makeScreen();
  s.submit('establish').resolve({ text: 'ok', thread: { id: 'thr_A', title: 'establish' } });
  check('3 established thread A', s.threadId === 'thr_A' && s.reasoning === false);

  const inflight = s.submit('question while it still exists');
  check('3 in flight', s.reasoning === true);

  s.removeCurrentThread();
  check('3 REASONING NOT STRANDED after delete', s.reasoning === false,
        'reasoning=' + s.reasoning);
  consistent(s, 'after delete');

  const r = inflight.resolve({ text: 'late reply', thread: { id: 'thr_A', title: 'establish' } });
  check('3 late response discarded', r === 'discarded', r);
  check('3 deleted thread not restored', s.threadId === null, String(s.threadId));
  check('3 messages not restored', s.messages.length === 0);
  check('3 reasoning still false', s.reasoning === false);

  const after = s.submit('starting over');
  check('3 COMPOSER STILL USABLE after delete', after.accepted === true,
        after.accepted ? '' : after.reason);
}

/* =================================================================
 * 4. Opening another thread mid-request.
 * ================================================================= */
{
  const s = makeScreen();
  s.submit('first').resolve({ text: 'ok', thread: { id: 'thr_A', title: 'first' } });
  const inflight = s.submit('second question');

  s.openThread('thr_B', { id: 'thr_B', title: 'other', messages: [{ role: 'USER', content: 'B stuff' }] });
  check('4 opened thread is idle', s.reasoning === false);
  check('4 opened thread shown', s.threadId === 'thr_B');

  const r = inflight.resolve({ text: 'late A reply', thread: { id: 'thr_A', title: 'first' } });
  check('4 late A response discarded', r === 'discarded', r);
  check('4 still showing B', s.threadId === 'thr_B', String(s.threadId));
  check('4 B transcript untouched', s.messages.length === 1 &&
        s.messages[0].content === 'B stuff', JSON.stringify(s.messages));
  check('4 B can send', s.submit('B question').accepted === true);
}

/* =================================================================
 * 5. Stale-response protections from AUDIT-CORR-001-D must survive.
 * ================================================================= */
{
  // superseded request, same conversation
  check('5 a newer request supersedes an older one',
    dispositionFor(
      { requestSeq: 1, conversationEpoch: 1, threadId: 'thr_A' },
      { requestSeq: 2, conversationEpoch: 1, threadId: 'thr_A' },
    ).apply === false);
  // conversation changed, null -> null
  const d = dispositionFor(
    { requestSeq: 1, conversationEpoch: 1, threadId: null },
    { requestSeq: 1, conversationEpoch: 2, threadId: null },
  );
  check('5 null -> null conversation change still rejected', d.apply === false, JSON.stringify(d));
  check('5 rejection names the conversation change',
    d.apply === false && d.reason === 'conversation-changed', JSON.stringify(d));
  // thread changed with the epoch untouched
  check('5 a thread change alone is still rejected',
    dispositionFor(
      { requestSeq: 1, conversationEpoch: 1, threadId: 'thr_A' },
      { requestSeq: 1, conversationEpoch: 1, threadId: 'thr_B' },
    ).apply === false);
  // matching ownership still applies
  check('5 matching ownership applies',
    dispositionFor(
      { requestSeq: 2, conversationEpoch: 2, threadId: null },
      { requestSeq: 2, conversationEpoch: 2, threadId: null },
    ).apply === true);

  // A request that has lost ownership must not be able to adopt a thread.
  const lc = new ConversationLifecycle();
  const owned = lc.beginRequest();
  lc.switchTo(null);
  const readopted = lc.adopt(owned, 'thr_SNEAKY');
  check('5 an abandoned request cannot adopt a thread',
    readopted.threadId === null && lc.current().threadId === null,
    JSON.stringify({ readopted, current: lc.current() }));
  check('5 an abandoned request cannot settle the screen',
    lc.settle(owned) === false && lc.isReasoning() === false);
}

if (failures.length) {
  console.log('FAILURES:\n  ' + failures.join('\n  '));
  process.exit(1);
}
console.log('ok');
"""


def _run_harness(tmp_path: Path) -> subprocess.CompletedProcess:
    typescript = _UI / "node_modules" / "typescript" / "lib" / "typescript.js"
    if not typescript.is_file():
        pytest.skip("ui/node_modules/typescript is not installed")
    harness = tmp_path / "harness.cjs"
    harness.write_text(textwrap.dedent(_HARNESS), encoding="utf-8")
    return subprocess.run(
        ["node", str(harness), str(typescript), str(_LIFECYCLE_TS), str(tmp_path)],
        capture_output=True, text=True, timeout=120,
    )


def test_f01_conversation_lifecycle(tmp_path: Path) -> None:
    """The whole request lifecycle: send, reply, send again, abandon, delete.

    Drives ConversationLifecycle — the object SaiHome itself holds — rather
    than re-implementing the rules, so this cannot pass while the component
    is broken in the way AUDIT-CORR-001-D was.
    """
    result = _run_harness(tmp_path)
    assert result.returncode == 0, f"\n{result.stdout}\n{result.stderr}"


def test_f01_sai_home_delegates_the_lifecycle_to_the_tested_object() -> None:
    """A tested helper is worthless if the component keeps its own copy.

    Only structural check that remains, and it exists purely to stop the
    component drifting away from the object these tests drive.
    """
    source = _USE_CONVERSATION.read_text(encoding="utf-8") + _SAI_HOME.read_text(encoding="utf-8")

    assert "new ConversationLifecycle()" in source, "SaiHome must hold the lifecycle object"
    for call in ("lifecycle.beginRequest()", "lifecycle.owns(", "lifecycle.adopt(",
                 "lifecycle.settle(", "lifecycle.switchTo("):
        assert call in source, f"SaiHome must route ownership through {call}"

    # The loose refs the lifecycle replaced must not come back alongside it.
    for legacy in ("requestSeqRef", "conversationEpochRef", "activeThreadRef"):
        assert legacy not in source, f"{legacy} duplicates state the lifecycle owns"

    # Every path that abandons the visible conversation clears the spinner in
    # the same handler — this is the defect removeThread had.
    for handler in ("startNewThread", "openThread", "removeThread"):
        start = source.index(f"const {handler}")
        # Up to the next top-level declaration — the dependency arrays are
        # formatted differently per handler, so brace matching is not safe.
        nxt = source.find("\n  const ", start + 1)
        body = source[start: nxt if nxt != -1 else len(source)]
        assert "lifecycle.switchTo(" in body, f"{handler} must invalidate ownership"
        assert "setReasoning(false)" in body, (
            f"{handler} must clear the spinner it just took ownership away from")
