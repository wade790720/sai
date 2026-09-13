"""Tests for Interrupt Manager scoring."""

from sai.core.interrupt_manager import Decision, InterruptLevel, InterruptManager
from sai.world.world_state import Interruptibility, UserState, WorldState


def test_interrupt_score_basic():
    im = InterruptManager()
    d = Decision(message="x", urgency=1.0, impact=1.0, confidence=1.0, novelty=1.0)
    ws = WorldState(user=UserState(interruptibility=Interruptibility.AVAILABLE))
    score = im.score(d, ws)
    assert 0.9 <= score <= 1.0


def test_focus_penalty_deep():
    im = InterruptManager()
    d = Decision(message="x", urgency=0.5, impact=0.5, confidence=0.5, novelty=0.5)
    deep = WorldState(user=UserState(interruptibility=Interruptibility.DEEP_FOCUS))
    avail = WorldState(user=UserState(interruptibility=Interruptibility.AVAILABLE))
    assert im.score(d, deep) < im.score(d, avail)


def test_levels():
    im = InterruptManager()
    high = Decision(message="h", urgency=1, impact=1, confidence=1, novelty=1)
    low = Decision(message="l", urgency=0.05, impact=0.05, confidence=0.05, novelty=0.05)
    ws = WorldState(user=UserState(interruptibility=Interruptibility.AVAILABLE))
    assert im.evaluate(high, ws).level == InterruptLevel.L3_INTERRUPT
    assert im.evaluate(low, ws).level == InterruptLevel.L0_IGNORE
