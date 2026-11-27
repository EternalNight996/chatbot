from __future__ import annotations

import base64

import pytest

from ccp.channels.security import CredentialVault
from support import MockChannelServer

TEST_KEY = base64.urlsafe_b64encode(b"0123456789abcdef0123456789abcdef")


@pytest.fixture()
def mock_server():
    server = MockChannelServer().start()
    try:
        yield server
    finally:
        server.stop()


@pytest.fixture()
def vault(tmp_path):
    return CredentialVault(tmp_path, key=TEST_KEY)
