from sai.models import secrets

CORPUS = [
    "", "plain text", "sk-", "sk-1234567", "sk-12345678", "xsk-abcdefgh9", "sk-ant-abcdefgh",
    "sk-proj-AAAAAAAA", "gsk_abcdefgh", "tvly-abcdefgh", "ya29.abc.def.gh", "1//abcdefgh",
    "line1\nsk-abcdefghij\nline3", "ｓk-abcdefghij", "a 1//x b ya29. c", "tvly-abc sk-ant-xyzxyzxyz",
]


def _slow(text: str) -> str:
    for pattern in secrets._SECRET_PATTERNS:
        text = pattern.sub("[REDACTED]", text)
    return text


def test_fast_path_matches_seven_substitutions():
    for text in CORPUS:
        assert secrets.redact(text) == _slow(text), text
