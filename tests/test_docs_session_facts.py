"""The docs once claimed a ping kept the session alive. It does not.

Measured on 2026-12-10 with the real browser touching the private page every ten
minutes: alive at 09:40, 09:50, 10:00, 10:10 and 10:20, dead at 10:30. Five
correct pings inside, session closed anyway. A doc that promises otherwise sends
people to build a keepalive that cannot work, so the claim is pinned here.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = (ROOT / "README.md", ROOT / "AGENTS.md")

#: "la mantiene viva" is fine when it comes negated ("un ping no la mantiene
#: viva"); what must never come back is the plain promise.
PROMISE = re.compile(r"(?<!\*\*no\*\* )(?<!no )la mantiene viva")
STALE = "caduca por inactividad"


def test_no_doc_promises_a_ping_keeps_the_session_alive():
    for path in DOCS:
        text = path.read_text(encoding="utf-8").lower()

        assert not PROMISE.search(text), "%s promete que un ping mantiene la sesión" % path.name
        assert STALE not in text, "%s sigue diciendo que caduca por inactividad" % path.name


def test_both_docs_carry_the_measured_cap():
    for path in DOCS:
        text = path.read_text(encoding="utf-8")

        assert "45-50" in text, "%s no dice cuánto dura la sesión" % path.name
        assert "2026-12-10" in text, "%s no fecha la medición" % path.name
