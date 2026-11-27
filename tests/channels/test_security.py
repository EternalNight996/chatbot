from __future__ import annotations

import base64

import httpx
import pytest

from ccp.channels.base import ChannelError
from ccp.channels.security import (
    CredentialVault,
    LruDedupe,
    RetryPolicy,
    mask_last4,
    public_credential_fields,
    request_json,
)

KEY = base64.urlsafe_b64encode(b"0123456789abcdef0123456789abcdef")


@pytest.fixture()
def vault(tmp_path):
    return CredentialVault(tmp_path, key=KEY)


def test_vault_roundtrip_and_prefix(tmp_path):
    vault = CredentialVault(tmp_path, key=KEY)
    ciphertext = vault.encrypt("super-secret-token")
    assert ciphertext.startswith("enc:v1:")
    assert "super-secret-token" not in ciphertext
    assert vault.decrypt(ciphertext) == "super-secret-token"


def test_vault_ciphertext_is_randomized(tmp_path):
    vault = CredentialVault(tmp_path, key=KEY)
    assert vault.encrypt("same") != vault.encrypt("same")


def test_vault_reads_legacy_plaintext(tmp_path):
    vault = CredentialVault(tmp_path, key=KEY)
    assert vault.decrypt("legacy-plain") == "legacy-plain"


def test_vault_tampered_ciphertext_raises(vault):
    ciphertext = vault.encrypt("abc")
    with pytest.raises(ChannelError) as caught:
        vault.decrypt(ciphertext[:-4] + "AAAA")
    assert caught.value.code == "credential_decrypt_failed"


def test_vault_key_file_created_and_reused(tmp_path):
    first = CredentialVault(tmp_path)
    key_file = tmp_path / "credential.key"
    assert key_file.exists() and key_file.stat().st_size > 0
    second = CredentialVault(tmp_path)
    assert second.decrypt(first.encrypt("persisted")) == "persisted"


def test_mask_last4_only_returns_tail():
    assert mask_last4("1234567890") == "7890"
    assert mask_last4("abc") == "***"
    assert mask_last4("") == ""


def test_public_fields_never_include_ciphertext(vault):
    ciphertext = vault.encrypt("telegram-token-1234")
    config = {"credentials": {"bot_token": ciphertext}}
    fields = public_credential_fields(config, ("bot_token", "webhook_secret"), vault)
    assert fields["bot_token"] == {"configured": True, "last4": "1234"}
    assert fields["webhook_secret"] == {"configured": False, "last4": ""}
    assert ciphertext not in str(fields)


def test_lru_dedupe_evicts_and_counts_hits():
    dedupe = LruDedupe(maxsize=16)
    for index in range(20):
        assert dedupe.check_and_add(f"k{index}") is True
    assert dedupe.check_and_add("k19") is False
    assert dedupe.hits == 1
    assert len(dedupe) <= 16


def test_retry_policy_delay_is_capped():
    policy = RetryPolicy(max_attempts=5, base_delay=1.0, max_delay=3.0)
    assert [policy.delay_for(n) for n in (1, 2, 3, 4)] == [1.0, 2.0, 3.0, 3.0]


async def test_request_json_uses_retry_after(mock_server):
    mock_server.on("GET", "/x", status=429, json={"retry_after": 0.01})
    mock_server.on("GET", "/x", json={"ok": True})
    delays: list[float] = []

    async def sleep(delay: float) -> None:
        delays.append(delay)

    async with httpx.AsyncClient() as client:
        payload, status, attempts = await request_json(
            client, "GET", mock_server.url("/x"), sleep=sleep, policy=RetryPolicy(max_attempts=3)
        )
    assert payload == {"ok": True} and status == 200 and attempts == 2
    assert delays == [pytest.approx(0.01)]


async def test_request_json_does_not_retry_401(mock_server):
    mock_server.on("GET", "/x", status=401, json={"error": "no"})
    async with httpx.AsyncClient() as client:
        with pytest.raises(ChannelError) as caught:
            await request_json(client, "GET", mock_server.url("/x"), policy=RetryPolicy(max_attempts=3))
    assert caught.value.code == "unauthorized"
    assert len(mock_server.calls("GET", "/x")) == 1
