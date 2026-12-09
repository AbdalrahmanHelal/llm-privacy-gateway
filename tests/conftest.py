import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from gateway.codes import Vault  # noqa: E402
from gateway.coder import Coder, Session  # noqa: E402
from gateway.names import NameIndex  # noqa: E402

KEY = b"test-key-" + b"x" * 32
NAMES = (ROOT / "demo" / "names.txt").read_text(encoding="utf-8").splitlines()


@pytest.fixture
def coder():
    return Coder(KEY, NameIndex(NAMES), Vault())


@pytest.fixture
def session():
    return Session()
