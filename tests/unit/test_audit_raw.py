import json

import pytest

from src.data.audit_raw import audit_archive
from src.data.generate_synthetic import digest


def test_real_archive_reconciles_inventory_and_preserves_raw(tmp_path):
    month = "2026-10"
    relative = "raw/marketscreener/2026-10-02/KAITO.csv"
    raw = tmp_path / relative
    raw.parent.mkdir(parents=True)
    original = (
        b"timestamp,symbol,rd_value,open,high,low,close,volume,signal_barrier\n"
        b"1790899200000,KAITO,0.2,1,1,1,1,0,ignored\n"
        b"1790899320000,KAITO,0.2,1,1,1,1,0,\n"
    )
    raw.write_bytes(original)
    inventory = tmp_path / "manifests"
    inventory.mkdir()
    checksum = digest(original)
    (inventory / f"{month}-sha256sums.txt").write_text(f"{checksum}  {relative}\n")
    entry = {"date": "2026-10-02", "name": raw.name}
    (inventory / f"{month}-download-manifest.json").write_text(
        json.dumps(
            {
                "source": "fixture",
                "month": month,
                "expected_files": [entry],
                "files": [
                    {
                        **entry,
                        "path": "/previous/machine/KAITO.csv",
                        "status": "reused_existing",
                        "sha256": checksum,
                        "bytes": len(original),
                        "audit": {"rows": 2},
                    }
                ],
                "successful_files": 1,
                "total_bytes": len(original),
                "total_rows": 2,
                "missing_dates": [],
            }
        )
    )
    summary = audit_archive(tmp_path, month)
    assert summary["data_origin"] == "real"
    assert not summary["training_ready"]
    assert summary["eligible_bars"] == 2
    assert summary["internal_unobserved_minutes"] == 1
    assert raw.read_bytes() == original
    manifest = json.loads(
        (tmp_path / f"derived/real/{month}/dataset-manifest.json").read_text()
    )
    assert manifest["timestamp_semantics"] == "unconfirmed"
    assert manifest["files"][0]["path"] == relative
    contract = tmp_path / "contract.json"
    contract.write_text(
        json.dumps(
            {
                "checksum_inventory_sha256": manifest["checksum_inventory_sha256"],
                "timestamp_semantics": "bar_close",
                "ohlcv_rd_available_at": "bar_close",
                "status": "user_confirmed_working_hypothesis",
            }
        )
    )
    summary = audit_archive(tmp_path, month, contract)
    assert summary["training_ready"]
    manifest = json.loads(
        (tmp_path / f"derived/real/{month}/dataset-manifest.json").read_text()
    )
    assert manifest["timestamp_semantics"] == "bar_close"
    raw.write_bytes(original.replace(b"ignored", b"altered"))
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        audit_archive(tmp_path, month)
