"""Raw dataset provenance verification and SHA-256 manifest generator (PRD §2.4, FR-DATA-01)."""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
from pathlib import Path
from typing import Any

import yaml

CHUNK_SIZE_BYTES = 8 * 1024 * 1024  # 8 MiB streaming hash buffer
REQUIRED_FILE_KEYS = ("transactions", "accounts", "patterns")
PLACEHOLDER_PREFIXES = ("<", "PASTE_", "TODO")


def compute_sha256(file_path: Path, chunk_size: int = CHUNK_SIZE_BYTES) -> str:
    """Compute hex SHA-256 digest of a file using streaming reads."""
    digest = hashlib.sha256()
    with file_path.open("rb") as fh:
        while True:
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def count_lines_fast(file_path: Path, chunk_size: int = CHUNK_SIZE_BYTES) -> int:
    """Count newline-delimited lines in a file without loading it into memory."""
    line_count = 0
    last_byte = b""
    with file_path.open("rb") as fh:
        while True:
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            line_count += chunk.count(b"\n")
            last_byte = chunk[-1:]
    if last_byte and last_byte != b"\n":
        line_count += 1
    return line_count


def load_dataset_pin(pin_config_path: Path) -> dict[str, Any]:
    """Load and structurally validate configs/dataset_pin.yaml."""
    if not pin_config_path.exists():
        raise FileNotFoundError(f"Dataset pin config not found: {pin_config_path}")

    raw_text = pin_config_path.read_text(encoding="utf-8").strip()
    if not raw_text:
        raise ValueError(
            f"Dataset pin config is empty: {pin_config_path}. "
            "Populate it with pinned HI-Small file paths and SHA-256 hashes (see docs/GETTING_STARTED.md)."
        )

    config = yaml.safe_load(raw_text)
    if not isinstance(config, dict):
        raise ValueError(f"Dataset pin config must be a YAML mapping: {pin_config_path}")

    files_cfg = config.get("files")
    if not isinstance(files_cfg, dict):
        raise ValueError(f"Dataset pin config missing 'files' mapping: {pin_config_path}")

    for key in REQUIRED_FILE_KEYS:
        entry = files_cfg.get(key)
        if not isinstance(entry, dict) or not entry.get("path") or not entry.get("sha256"):
            raise ValueError(
                f"Dataset pin config missing required path/sha256 for files.{key} in {pin_config_path}"
            )
        expected_hash = str(entry["sha256"]).strip()
        if any(expected_hash.startswith(prefix) for prefix in PLACEHOLDER_PREFIXES):
            raise ValueError(
                f"Dataset pin config still contains placeholder SHA-256 for files.{key}: {expected_hash}"
            )

    return config


def verify_raw_files(
    pin_config_path: Path = Path("configs/dataset_pin.yaml"),
    manifest_out_path: Path | None = Path("artifacts/data/download_manifest.json"),
    repo_root: Path | None = None,
) -> dict[str, Any]:
    """Verify all pinned HI-Small raw files against SHA-256 hashes and write download manifest."""
    config = load_dataset_pin(pin_config_path)
    base_dir = repo_root if repo_root is not None else Path.cwd()

    file_records: dict[str, dict[str, Any]] = {}
    for key in REQUIRED_FILE_KEYS:
        entry = config["files"][key]
        raw_path = Path(entry["path"])
        resolved_path = raw_path if raw_path.is_absolute() else base_dir / raw_path
        if not resolved_path.exists():
            raise FileNotFoundError(f"Pinned raw file missing for '{key}': {resolved_path}")

        expected_sha256 = str(entry["sha256"]).strip().lower()
        actual_sha256 = compute_sha256(resolved_path).lower()
        if actual_sha256 != expected_sha256:
            raise ValueError(
                f"SHA-256 mismatch for '{key}' ({resolved_path}): "
                f"expected={expected_sha256}, actual={actual_sha256}"
            )

        file_records[key] = {
            "path": str(raw_path),
            "size_bytes": resolved_path.stat().st_size,
            "line_count": count_lines_fast(resolved_path),
            "expected_sha256": expected_sha256,
            "actual_sha256": actual_sha256,
            "verified": True,
        }

    manifest: dict[str, Any] = {
        "schema_version": "1.0.0",
        "dataset_name": config.get("dataset_name", "IBM AML-Data HI-Small"),
        "source": config.get(
            "source",
            "https://www.kaggle.com/datasets/ealtman2019/ibm-transactions-for-anti-money-laundering-aml",
        ),
        "pinned_revision": config.get("pinned_revision", "unverified_local"),
        "license": config.get("license", "CDLA-Sharing-1.0"),
        "synthetic_data": bool(config.get("synthetic_data", True)),
        "verified_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "pin_config_path": str(pin_config_path),
        "pin_config_sha256": compute_sha256(pin_config_path),
        "all_verified": True,
        "files": file_records,
    }

    if manifest_out_path is not None:
        manifest_out_path.parent.mkdir(parents=True, exist_ok=True)
        manifest_out_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    return manifest


def print_local_hashes(raw_dir: Path) -> dict[str, str]:
    """Helper to print local SHA-256 hashes for populating configs/dataset_pin.yaml."""
    mapping = {
        "transactions": raw_dir / "HI-Small_Trans.csv",
        "accounts": raw_dir / "HI-Small_accounts.csv",
        "patterns": raw_dir / "HI-Small_Patterns.txt",
    }
    hashes: dict[str, str] = {}
    for key, path in mapping.items():
        if not path.exists():
            raise FileNotFoundError(f"Expected raw file not found: {path}")
        hashes[key] = compute_sha256(path)
    return hashes


def main() -> None:
    parser = argparse.ArgumentParser(description="Verify HI-Small raw files and emit download manifest.")
    parser.add_argument(
        "--pin-config",
        type=Path,
        default=Path("configs/dataset_pin.yaml"),
        help="Path to dataset_pin.yaml",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("artifacts/data/download_manifest.json"),
        help="Output manifest JSON path",
    )
    parser.add_argument(
        "--print-hashes",
        type=Path,
        default=None,
        help="Compute and print SHA-256 hashes for raw files in the given directory without writing pin config.",
    )
    args = parser.parse_args()

    if args.print_hashes is not None:
        hashes = print_local_hashes(args.print_hashes)
        print(json.dumps(hashes, indent=2))
        return

    manifest = verify_raw_files(pin_config_path=args.pin_config, manifest_out_path=args.output)
    print(f"Verified {len(manifest['files'])} pinned HI-Small files -> {args.output}")


if __name__ == "__main__":
    main()
