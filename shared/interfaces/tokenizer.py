"""Abstract Tokenizer interface for bank-only domain-separated tokenisation."""

from __future__ import annotations

from abc import ABC, abstractmethod


class Tokenizer(ABC):
    """Bank-side tokenizer (HMAC prototype -> OPRF/PSI or HSM/TEE in prod)."""

    @abstractmethod
    def tokenize_account(self, normalized_bank_id: str, account_number: str, token_period_id: str) -> str:
        """Return domain-separated token for acct|bank|account|period."""

    @abstractmethod
    def tokenize_entity(self, entity_id: str, token_period_id: str) -> str:
        """Return domain-separated token for entity|entity_id|period."""

    @property
    @abstractmethod
    def key_version(self) -> str:
        """Active token-key version identifier."""
