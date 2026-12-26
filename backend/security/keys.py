"""Per-bank Ed25519 signing keys and server-side public-key registry (PRD 8.4-8.5)."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Optional

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519


class KeyStatus(str, Enum):
    ACTIVE = "active"
    REVOKED = "revoked"
    EXPIRED = "expired"


class KeyErrorBase(Exception):
    """Base exception for key loading and registry validation errors."""


class UnknownKeyError(KeyErrorBase):
    """Raised when a bank public key is not registered."""


class RevokedKeyError(KeyErrorBase):
    """Raised when a bank public key has been revoked."""


class ExpiredKeyError(KeyErrorBase):
    """Raised when a bank public key is outside its validity interval."""


def default_keys_base_path() -> Path:
    """Return configured key directory, defaulting to ~/.finshield_dev_keys."""
    env_dir = os.environ.get("FINSHIELD_KEYS_DIR")
    if env_dir:
        return Path(env_dir).expanduser()
    return Path.home() / ".finshield_dev_keys"


@dataclass(frozen=True)
class PublicKeyRecord:
    """Server-side public key registration metadata (never stores private keys)."""

    bank_id: str
    key_version: str
    public_key: ed25519.Ed25519PublicKey
    status: KeyStatus = KeyStatus.ACTIVE
    valid_from: Optional[datetime] = None
    valid_until: Optional[datetime] = None
    revocation_reason: Optional[str] = None


def _ensure_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def load_bank_signing_private_key(
    bank_id: str,
    base_path: Optional[Path | str] = None,
) -> ed25519.Ed25519PrivateKey:
    """Bank-side only: load per-bank Ed25519 signing private key from banks/<bank_id>/signing_private.pem."""
    root = Path(base_path).expanduser() if base_path is not None else default_keys_base_path()
    key_path = root / "banks" / bank_id / "signing_private.pem"
    if not key_path.is_file():
        raise FileNotFoundError(f"Signing private key not found for {bank_id}: {key_path}")
    loaded = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
    if not isinstance(loaded, ed25519.Ed25519PrivateKey):
        raise TypeError(f"Expected Ed25519PrivateKey for {bank_id}, got {type(loaded).__name__}")
    return loaded


def load_bank_hmac_secret(
    key_version: str = "v1",
    base_path: Optional[Path | str] = None,
) -> tuple[bytes, str, str]:
    """Bank-side only: load shared HMAC-SHA-256 secret from banks/hmac_<version>.json.

    Server-side modules MUST NEVER call this function.
    Returns (hmac_key_bytes, key_version, token_period_id).
    """
    root = Path(base_path).expanduser() if base_path is not None else default_keys_base_path()
    hmac_path = root / "banks" / f"hmac_{key_version}.json"
    if not hmac_path.is_file():
        raise FileNotFoundError(f"Bank HMAC key file not found: {hmac_path}")
    raw = json.loads(hmac_path.read_text(encoding="utf-8"))
    key_hex = raw.get("hmac_key_hex")
    if not isinstance(key_hex, str) or not key_hex:
        raise ValueError(f"Malformed HMAC key file (missing hmac_key_hex): {hmac_path}")
    key_bytes = bytes.fromhex(key_hex)
    loaded_version = str(raw.get("key_version", key_version))
    period_id = str(raw.get("token_period_id", ""))
    if not period_id:
        raise ValueError(f"Malformed HMAC key file (missing token_period_id): {hmac_path}")
    return key_bytes, loaded_version, period_id


class ServerPublicKeyRegistry:
    """Server-side registry of bank Ed25519 public keys, validity intervals, and revocations.

    Strict isolation: only accesses server/bank_pubkeys/ and has no path to private or HMAC keys.
    """

    def __init__(self, server_pubkeys_dir: Optional[Path | str] = None, base_path: Optional[Path | str] = None) -> None:
        if server_pubkeys_dir is not None:
            pub_dir = Path(server_pubkeys_dir).expanduser()
        else:
            root = Path(base_path).expanduser() if base_path is not None else default_keys_base_path()
            pub_dir = root / "server" / "bank_pubkeys"

        # Guard against accidentally pointing server registry at bank private/HMAC directories.
        parts_lower = {part.lower() for part in pub_dir.parts}
        if "banks" in parts_lower or any("hmac" in part.lower() or "private" in part.lower() for part in pub_dir.parts):
            raise PermissionError("ServerPublicKeyRegistry cannot point to bank private or HMAC directories")

        self._pubkeys_dir = pub_dir
        self._records: dict[str, PublicKeyRecord] = {}

    @property
    def pubkeys_dir(self) -> Path:
        return self._pubkeys_dir

    def load_from_directory(self) -> dict[str, PublicKeyRecord]:
        """Load all *.pem public keys from server/bank_pubkeys/ (with optional *.meta.json)."""
        if not self._pubkeys_dir.is_dir():
            raise FileNotFoundError(f"Server bank_pubkeys directory not found: {self._pubkeys_dir}")

        for pem_path in sorted(self._pubkeys_dir.glob("*.pem")):
            lower_name = pem_path.name.lower()
            if "private" in lower_name or "hmac" in lower_name:
                raise PermissionError(f"Refusing to load non-public key file in server registry: {pem_path.name}")
            bank_id = pem_path.stem
            loaded = serialization.load_pem_public_key(pem_path.read_bytes())
            if not isinstance(loaded, ed25519.Ed25519PublicKey):
                raise TypeError(f"Expected Ed25519PublicKey for {bank_id}, got {type(loaded).__name__}")

            status = KeyStatus.ACTIVE
            key_version = "v1"
            valid_from: Optional[datetime] = None
            valid_until: Optional[datetime] = None
            revocation_reason: Optional[str] = None

            meta_path = pem_path.with_suffix(".meta.json")
            if meta_path.is_file():
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                status = KeyStatus(meta.get("status", KeyStatus.ACTIVE.value))
                key_version = str(meta.get("key_version", "v1"))
                if meta.get("valid_from"):
                    valid_from = _ensure_utc(datetime.fromisoformat(meta["valid_from"].replace("Z", "+00:00")))
                if meta.get("valid_until"):
                    valid_until = _ensure_utc(datetime.fromisoformat(meta["valid_until"].replace("Z", "+00:00")))
                revocation_reason = meta.get("revocation_reason")

            self._records[bank_id] = PublicKeyRecord(
                bank_id=bank_id,
                key_version=key_version,
                public_key=loaded,
                status=status,
                valid_from=valid_from,
                valid_until=valid_until,
                revocation_reason=revocation_reason,
            )
        return dict(self._records)

    def register_key(
        self,
        bank_id: str,
        public_key: ed25519.Ed25519PublicKey,
        key_version: str = "v1",
        status: KeyStatus = KeyStatus.ACTIVE,
        valid_from: Optional[datetime] = None,
        valid_until: Optional[datetime] = None,
    ) -> PublicKeyRecord:
        """Programmatically register or rotate a bank's Ed25519 public key."""
        if not isinstance(public_key, ed25519.Ed25519PublicKey):
            raise TypeError("Only Ed25519PublicKey instances can be registered")
        record = PublicKeyRecord(
            bank_id=bank_id,
            key_version=key_version,
            public_key=public_key,
            status=status,
            valid_from=_ensure_utc(valid_from),
            valid_until=_ensure_utc(valid_until),
        )
        self._records[bank_id] = record
        return record

    def revoke_key(self, bank_id: str, reason: str = "revoked") -> PublicKeyRecord:
        """Mark a registered bank public key as revoked."""
        existing = self._records.get(bank_id)
        if existing is None:
            raise UnknownKeyError(f"Cannot revoke unknown bank key: {bank_id}")
        revoked = PublicKeyRecord(
            bank_id=existing.bank_id,
            key_version=existing.key_version,
            public_key=existing.public_key,
            status=KeyStatus.REVOKED,
            valid_from=existing.valid_from,
            valid_until=existing.valid_until,
            revocation_reason=reason,
        )
        self._records[bank_id] = revoked
        return revoked

    def get_active_key(self, bank_id: str, at_time: Optional[datetime] = None) -> PublicKeyRecord:
        """Resolve an active, non-revoked, in-window public key for bank_id."""
        record = self._records.get(bank_id)
        if record is None:
            raise UnknownKeyError(f"Unknown bank signing key for sender_bank_id='{bank_id}'")
        if record.status == KeyStatus.REVOKED:
            raise RevokedKeyError(
                f"Signing key for '{bank_id}' is revoked ({record.revocation_reason or 'no reason'})"
            )
        if record.status == KeyStatus.EXPIRED:
            raise ExpiredKeyError(f"Signing key for '{bank_id}' is marked expired")

        now = _ensure_utc(at_time) or datetime.now(timezone.utc)
        if record.valid_from is not None and now < record.valid_from:
            raise ExpiredKeyError(f"Signing key for '{bank_id}' is not yet valid before {record.valid_from.isoformat()}")
        if record.valid_until is not None and now > record.valid_until:
            raise ExpiredKeyError(f"Signing key for '{bank_id}' expired at {record.valid_until.isoformat()}")
        return record

    def list_metadata(self) -> list[dict[str, Optional[str]]]:
        """Return safe public-key registry metadata without raw key material."""
        return [
            {
                "bank_id": rec.bank_id,
                "key_version": rec.key_version,
                "status": rec.status.value,
                "valid_from": rec.valid_from.isoformat() if rec.valid_from else None,
                "valid_until": rec.valid_until.isoformat() if rec.valid_until else None,
                "revocation_reason": rec.revocation_reason,
            }
            for rec in self._records.values()
        ]
