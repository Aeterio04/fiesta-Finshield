"""Bank-ID normalization and composite (normalized_bank_id, account_id) entity indexing (PRD §3.2, §3.7)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import polars as pl

NORMALIZATION_VERSION = "bank_strip_leading_zero_keep_single_zero_acct_preserved_v1"
COMPOSITE_KEY_SEPARATOR = "::"


def normalize_bank_id(raw_bank_id: str) -> str:
    """Normalize a source bank ID while preserving a single '0' for all-zero values.

    - Trims surrounding whitespace.
    - Remains a string (never cast to int).
    - Removes leading zeroes, preserving '0' if the value is all zeroes.
    """
    if raw_bank_id is None:
        raise ValueError("Bank ID cannot be None.")
    stripped = str(raw_bank_id).strip()
    if stripped == "":
        raise ValueError("Bank ID cannot be empty or whitespace-only.")
    normalized = stripped.lstrip("0")
    return normalized if normalized != "" else "0"


def normalize_bank_id_expr(col_name: str) -> pl.Expr:
    """Vectorized Polars expression equivalent of normalize_bank_id()."""
    trimmed = pl.col(col_name).cast(pl.Utf8).str.strip_chars()
    without_zeros = trimmed.str.replace(r"^0+", "")
    return (
        pl.when(trimmed.is_null() | (trimmed == ""))
        .then(pl.lit(None, dtype=pl.Utf8))
        .when(without_zeros == "")
        .then(pl.lit("0"))
        .otherwise(without_zeros)
    )


def make_composite_account_key(normalized_bank_id: str, account_number: str) -> str:
    """Build deterministic composite account key from normalized bank ID and untouched account string."""
    bank_norm = normalize_bank_id(normalized_bank_id)
    if account_number is None:
        raise ValueError("Account number cannot be None.")
    acct_str = str(account_number)
    if acct_str == "":
        raise ValueError("Account number cannot be empty.")
    if COMPOSITE_KEY_SEPARATOR in bank_norm or COMPOSITE_KEY_SEPARATOR in acct_str:
        raise ValueError(
            f"Separator '{COMPOSITE_KEY_SEPARATOR}' unexpectedly found in ({bank_norm!r}, {acct_str!r})."
        )
    return f"{bank_norm}{COMPOSITE_KEY_SEPARATOR}{acct_str}"


def make_composite_key_expr(bank_norm_col: str, account_col: str) -> pl.Expr:
    """Vectorized Polars expression for composite account key."""
    return pl.col(bank_norm_col) + pl.lit(COMPOSITE_KEY_SEPARATOR) + pl.col(account_col)


def assert_separator_free(df: pl.DataFrame, columns: list[str]) -> None:
    """Ensure the composite key separator does not collide with raw source identifiers."""
    for col in columns:
        hits = df.select(pl.col(col).str.contains(COMPOSITE_KEY_SEPARATOR, literal=True).any()).item()
        if hits:
            raise ValueError(
                f"Column '{col}' contains composite separator '{COMPOSITE_KEY_SEPARATOR}', risking key collisions."
            )


def enrich_transactions_with_keys(tx_df: pl.DataFrame) -> pl.DataFrame:
    """Add normalized bank IDs and composite entity keys to raw transaction dataframe.

    Preserves raw_from_bank, raw_to_bank, src_account, and dst_account verbatim.
    """
    required = {"raw_from_bank", "src_account", "raw_to_bank", "dst_account"}
    missing = required - set(tx_df.columns)
    if missing:
        raise ValueError(f"Transactions dataframe missing required columns: {sorted(missing)}")

    out = tx_df.with_columns(
        [
            normalize_bank_id_expr("raw_from_bank").alias("src_bank_norm"),
            normalize_bank_id_expr("raw_to_bank").alias("dst_bank_norm"),
        ]
    )

    if out["src_bank_norm"].null_count() > 0 or out["dst_bank_norm"].null_count() > 0:
        raise ValueError("Null or empty bank ID encountered during normalization.")

    if out["src_account"].null_count() > 0 or out["dst_account"].null_count() > 0:
        raise ValueError("Null account identifier encountered during composite-key construction.")

    assert_separator_free(out, ["src_bank_norm", "src_account", "dst_bank_norm", "dst_account"])

    return out.with_columns(
        [
            make_composite_key_expr("src_bank_norm", "src_account").alias("src_entity_key"),
            make_composite_key_expr("dst_bank_norm", "dst_account").alias("dst_entity_key"),
        ]
    )


def enrich_accounts_with_keys(accounts_df: pl.DataFrame) -> pl.DataFrame:
    """Add normalized bank ID and composite entity key to raw accounts metadata dataframe.

    Does NOT strip leading zeroes from account_number.
    """
    required = {"raw_bank_id", "account_number"}
    missing = required - set(accounts_df.columns)
    if missing:
        raise ValueError(f"Accounts dataframe missing required columns: {sorted(missing)}")

    out = accounts_df.with_columns(normalize_bank_id_expr("raw_bank_id").alias("bank_id_norm"))
    if out["bank_id_norm"].null_count() > 0:
        raise ValueError("Null or empty Bank ID encountered in accounts metadata.")
    if out["account_number"].null_count() > 0:
        raise ValueError("Null Account Number encountered in accounts metadata.")

    assert_separator_free(out, ["bank_id_norm", "account_number"])

    return out.with_columns(
        make_composite_key_expr("bank_id_norm", "account_number").alias("entity_key")
    )


def compute_entity_metadata_stats(
    accounts_keyed: pl.DataFrame,
    bank_to_client: pl.DataFrame | None = None,
) -> dict[str, Any]:
    """Compute synthetic Entity ID linkage statistics per PRD §3.7."""
    stats: dict[str, Any] = {
        "metadata_row_count": accounts_keyed.height,
        "distinct_composite_accounts_in_metadata": accounts_keyed["entity_key"].n_unique(),
        "duplicate_composite_accounts_in_metadata": (
            accounts_keyed.height - accounts_keyed["entity_key"].n_unique()
        ),
    }

    if "entity_id" not in accounts_keyed.columns:
        return stats

    non_null = accounts_keyed.filter(pl.col("entity_id").is_not_null() & (pl.col("entity_id") != ""))
    stats["distinct_entity_ids"] = non_null["entity_id"].n_unique()

    grouped = non_null.group_by("entity_id").agg(
        [
            pl.col("entity_key").n_unique().alias("n_accounts"),
            pl.col("bank_id_norm").n_unique().alias("n_source_banks"),
        ]
    )
    stats["multi_account_entities"] = grouped.filter(pl.col("n_accounts") > 1).height
    stats["multi_source_bank_entities"] = grouped.filter(pl.col("n_source_banks") > 1).height

    if bank_to_client is not None:
        mapped = non_null.join(
            bank_to_client.select(["normalized_bank_id", "client_id"]),
            left_on="bank_id_norm",
            right_on="normalized_bank_id",
            how="left",
        )
        unresolved = mapped["client_id"].null_count()
        stats["unresolved_metadata_bank_rows"] = unresolved
        cross_client = (
            mapped.group_by("entity_id")
            .agg(pl.col("client_id").n_unique().alias("n_clients"))
            .filter(pl.col("n_clients") > 1)
            .height
        )
        stats["cross_consortium_entity_ids"] = cross_client

    return stats


def build_entity_index(
    tx_keyed: pl.DataFrame,
    accounts_keyed: pl.DataFrame,
    output_parquet: Path = Path("artifacts/data/entity_index.parquet"),
    stats_out_json: Path | None = None,
    bank_to_client: pl.DataFrame | None = None,
) -> tuple[pl.DataFrame, dict[str, Any]]:
    """Construct deduplicated composite-account entity index joining transaction endpoints & metadata.

    NOTE: entity_id, entity_name, and bank_name are LOCAL-ONLY metadata columns and must never
    be included in ML input matrices or central server payloads.
    """
    src_nodes = tx_keyed.select(
        [
            pl.col("src_entity_key").alias("entity_key"),
            pl.col("src_bank_norm").alias("bank_id_norm"),
            pl.col("src_account").alias("account_number"),
        ]
    )
    dst_nodes = tx_keyed.select(
        [
            pl.col("dst_entity_key").alias("entity_key"),
            pl.col("dst_bank_norm").alias("bank_id_norm"),
            pl.col("dst_account").alias("account_number"),
        ]
    )

    tx_entities = (
        pl.concat([src_nodes, dst_nodes], how="vertical")
        .unique(subset=["entity_key"])
        .with_columns(pl.lit(True).alias("seen_in_transactions"))
    )

    meta_cols = ["entity_key", "bank_id_norm", "account_number"]
    for optional in ("bank_name", "entity_id", "entity_name"):
        if optional in accounts_keyed.columns:
            meta_cols.append(optional)

    meta_dedup = (
        accounts_keyed.select(meta_cols)
        .unique(subset=["entity_key"], keep="first")
        .with_columns(pl.lit(True).alias("seen_in_accounts_metadata"))
    )

    # Outer join keeps both transaction-only unresolved refs and metadata-only accounts visible.
    index_df = tx_entities.join(
        meta_dedup,
        on="entity_key",
        how="full",
        coalesce=True,
        suffix="_meta",
    ).with_columns(
        [
            pl.coalesce([pl.col("bank_id_norm"), pl.col("bank_id_norm_meta")]).alias("bank_id_norm"),
            pl.coalesce([pl.col("account_number"), pl.col("account_number_meta")]).alias("account_number"),
            pl.col("seen_in_transactions").fill_null(False),
            pl.col("seen_in_accounts_metadata").fill_null(False),
        ]
    ).drop(["bank_id_norm_meta", "account_number_meta"])

    if bank_to_client is not None:
        index_df = index_df.join(
            bank_to_client.select(["normalized_bank_id", "client_id"]),
            left_on="bank_id_norm",
            right_on="normalized_bank_id",
            how="left",
        )

    index_df = index_df.sort("entity_key")

    output_parquet.parent.mkdir(parents=True, exist_ok=True)
    index_df.write_parquet(output_parquet)

    n_tx_entities = tx_entities.height
    n_tx_unresolved_meta = index_df.filter(
        pl.col("seen_in_transactions") & ~pl.col("seen_in_accounts_metadata")
    ).height
    n_meta_no_tx = index_df.filter(
        ~pl.col("seen_in_transactions") & pl.col("seen_in_accounts_metadata")
    ).height

    stats: dict[str, Any] = {
        "normalization_version": NORMALIZATION_VERSION,
        "composite_key_separator": COMPOSITE_KEY_SEPARATOR,
        "distinct_src_entities": tx_keyed["src_entity_key"].n_unique(),
        "distinct_dst_entities": tx_keyed["dst_entity_key"].n_unique(),
        "distinct_union_tx_entities": n_tx_entities,
        "tx_entities_matched_in_metadata": n_tx_entities - n_tx_unresolved_meta,
        "tx_entities_unresolved_in_metadata": n_tx_unresolved_meta,
        "metadata_entities_not_in_transactions": n_meta_no_tx,
        "total_entity_index_rows": index_df.height,
        "local_only_metadata_columns": [
            c for c in ("bank_name", "entity_id", "entity_name") if c in index_df.columns
        ],
    }
    stats.update(compute_entity_metadata_stats(accounts_keyed, bank_to_client=bank_to_client))

    if stats_out_json is not None:
        stats_out_json.parent.mkdir(parents=True, exist_ok=True)
        stats_out_json.write_text(json.dumps(stats, indent=2), encoding="utf-8")

    return index_df, stats
