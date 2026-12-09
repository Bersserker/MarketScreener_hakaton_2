import argparse
import json
import re
from collections import Counter
from datetime import UTC, date, datetime
from pathlib import Path

from src.data.audit import inspect_bars
from src.data.generate_synthetic import COLUMNS, MINUTE, digest, json_bytes

DAY = 1440 * MINUTE
SUCCESS = {"downloaded", "reused_existing"}


def archive_path(record, month):
    day, name = record["date"], record["name"]
    if (
        not day.startswith(f"{month}-")
        or date.fromisoformat(day).isoformat() != day
        or not re.fullmatch(r"[a-zA-Z0-9_.-]+\.csv", name)
    ):
        raise ValueError(f"Invalid archive entry: {day}/{name}")
    return f"raw/marketscreener/{day}/{name}"


def archive_entries(download, checksum_payload, month):
    if download["month"] != month:
        raise ValueError("Download manifest month mismatch")
    checksums = {}
    for line in checksum_payload.decode("utf-8-sig").splitlines():
        sha, relative = line.split(maxsplit=1)
        if relative in checksums or not re.fullmatch(r"[a-f0-9]{64}", sha):
            raise ValueError(f"Invalid or duplicate checksum: {relative}")
        checksums[relative] = sha
    expected = {archive_path(record, month) for record in download["expected_files"]}
    files = {}
    for record in download["files"]:
        if record["status"] not in SUCCESS:
            continue
        relative = archive_path(record, month)
        if relative in files or checksums.get(relative) != record["sha256"]:
            raise ValueError(f"Conflicting manifest entries: {relative}")
        files[relative] = record
    if set(files) != set(checksums) or set(files) != expected:
        raise ValueError(
            "File lists disagree between download manifest and SHA-256 inventory"
        )
    if not files or len(files) != download["successful_files"]:
        raise ValueError("Download manifest file count mismatch")
    return files


def verified_bars(path, record):
    payload = path.read_bytes()
    if len(payload) != record["bytes"] or digest(payload) != record["sha256"]:
        raise ValueError(f"Size or SHA-256 mismatch: {path}")
    bars, summary = inspect_bars(payload)
    if summary["input_rows"] != record["audit"]["rows"]:
        raise ValueError(f"Row count mismatch: {path}")
    symbol = Path(record["name"]).stem
    start = (
        int(datetime.fromisoformat(record["date"]).replace(tzinfo=UTC).timestamp())
        * 1000
    )
    correct = (
        bars.symbol.eq(symbol)
        & bars.timestamp.ge(start)
        & bars.timestamp.lt(start + DAY)
    )
    summary["wrong_symbol_or_utc_date"] = int((~correct).sum())
    bars = bars.loc[correct]
    summary["eligible_bars"] = len(bars)
    return bars, summary


def audit_file(path, record):
    bars, summary = verified_bars(path, record)
    delta = bars.timestamp.diff().dropna()
    summary["internal_gap_intervals"] = int(delta.gt(MINUTE).sum())
    summary["internal_unobserved_minutes"] = int((delta // MINUTE - 1).sum())
    if bars.empty:
        return summary, {}
    return summary, {
        "first_timestamp_ms": int(bars.timestamp.iloc[0]),
        "last_timestamp_ms": int(bars.timestamp.iloc[-1]),
        "min": bars[COLUMNS].min().to_dict(),
        "max": bars[COLUMNS].max().to_dict(),
    }


def audit_archive(data_root, month, contract_path=None):
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month):
        raise ValueError("Expected archive month YYYY-MM")
    download_path = data_root / f"manifests/{month}-download-manifest.json"
    checksum_path = data_root / f"manifests/{month}-sha256sums.txt"
    download_payload, checksum_payload = (
        download_path.read_bytes(),
        checksum_path.read_bytes(),
    )
    download = json.loads(download_payload)
    files = archive_entries(download, checksum_payload, month)
    contract = None
    if contract_path is not None:
        contract = json.loads(contract_path.read_bytes())
        if (
            contract.get("checksum_inventory_sha256") != digest(checksum_payload)
            or contract.get("timestamp_semantics") != "bar_close"
            or contract.get("ohlcv_rd_available_at") != "bar_close"
            or contract.get("status") != "user_confirmed_working_hypothesis"
        ):
            raise ValueError("Timestamp contract does not match the archive")
    actual = {
        path.relative_to(data_root).as_posix()
        for path in (data_root / "raw/marketscreener").glob(f"{month}-*/*.csv")
    }
    if actual != set(files):
        raise ValueError(
            f"Archive inventory mismatch: missing={sorted(set(files) - actual)[:5]}, "
            f"unlisted={sorted(actual - set(files))[:5]}"
        )

    totals, inventory, instruments = Counter(), [], {}
    for relative, record in sorted(files.items()):
        summary, coverage = audit_file(data_root / relative, record)
        totals.update(
            {
                key: int(value)
                for key, value in summary.items()
                if key != "signal_barrier_present"
            }
        )
        totals["files_with_signal_barrier"] += summary["signal_barrier_present"]
        totals["files_with_internal_gaps"] += bool(summary["internal_gap_intervals"])
        totals["size_bytes"] += record["bytes"]
        row = {
            "path": relative,
            "sha256": record["sha256"],
            "size_bytes": record["bytes"],
            "date": record["date"],
            "symbol": Path(record["name"]).stem,
            **summary,
            **coverage,
        }
        inventory.append(row)
        if coverage:
            instrument = instruments.setdefault(
                row["symbol"],
                {
                    "files": 0,
                    "rows": 0,
                    "first_timestamp_ms": coverage["first_timestamp_ms"],
                    "between_file_discontinuities": 0,
                    "between_file_elapsed_unobserved_minutes": 0,
                },
            )
            if instrument["files"]:
                elapsed = (
                    coverage["first_timestamp_ms"] - instrument["last_timestamp_ms"]
                ) // MINUTE
                instrument["between_file_discontinuities"] += elapsed > 1
                instrument["between_file_elapsed_unobserved_minutes"] += max(
                    0, elapsed - 1
                )
            instrument["files"] += 1
            instrument["rows"] += summary["eligible_bars"]
            instrument["last_timestamp_ms"] = coverage["last_timestamp_ms"]
    if (
        totals["input_rows"] != download["total_rows"]
        or totals["size_bytes"] != download["total_bytes"]
    ):
        raise ValueError("Aggregate row or byte count mismatch")
    manifest = {
        "schema_version": 1,
        "dataset_id": f"marketscreener-{month}-{digest(checksum_payload)[:12]}",
        "data_origin": "real",
        "month": month,
        "source": download["source"],
        "rd_source": "marketscreener_static_daily_csv",
        "timestamp_unit": "unix_ms_utc",
        "timestamp_semantics": contract["timestamp_semantics"]
        if contract
        else "unconfirmed",
        "calendar": "unconfirmed",
        "training_ready": contract is not None,
        "availability_contract": contract,
        "rows": totals["input_rows"],
        "size_bytes": totals["size_bytes"],
        "download_manifest_sha256": digest(download_payload),
        "checksum_inventory_sha256": digest(checksum_payload),
        "period_utc": [
            datetime.fromtimestamp(bound / 1000, UTC).isoformat()
            for bound in (
                min(row["first_timestamp_ms"] for row in instruments.values()),
                max(row["last_timestamp_ms"] for row in instruments.values()),
            )
        ],
        "missing_catalog_dates": download["missing_dates"],
        "files": inventory,
    }
    summary = {
        "dataset_id": manifest["dataset_id"],
        "data_origin": "real",
        "training_ready": manifest["training_ready"],
        "files": len(files),
        "observed_dates": len({row["date"] for row in inventory}),
        "symbols": len(instruments),
        "period_utc": manifest["period_utc"],
        "missing_catalog_dates": manifest["missing_catalog_dates"],
        **totals,
        "instruments": instruments,
    }
    output = data_root / "derived/real" / month
    output.mkdir(parents=True, exist_ok=True)
    (output / "dataset-manifest.json").write_bytes(json_bytes(manifest))
    (output / "audit.json").write_bytes(json_bytes(summary))
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Verify and audit the local MarketScreener archive"
    )
    parser.add_argument("--data-root", type=Path, default=Path("data"))
    parser.add_argument("--month", default="2026-10")
    parser.add_argument("--contract", type=Path)
    args = parser.parse_args()
    summary = audit_archive(args.data_root, args.month, args.contract)
    print(
        summary["dataset_id"],
        summary["files"],
        "verified files,",
        summary["input_rows"],
        "rows",
    )
