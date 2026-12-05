"""Trip loader: land each selected month from the GCS bucket in data/raw, untouched (interface I2).

Original:  data/raw/trips/zip/YYYYMM/<generation>.zip         bucket object byte for byte, crc32c verified
Copy:      data/raw/trips/parquet/month=YYYYMM/part-0.parquet  every CSV of the zip, every column as text
Manifest:  data/raw/trips/_manifest.jsonl                      one line per month and generation loaded

A month whose generation is already in the manifest is skipped (D11). Run alone: `python -m loaders.trips`.
"""

from __future__ import annotations

import base64
import logging
import os
import shutil
import zipfile
from pathlib import Path

import duckdb
import google_crc32c

from common.rawio import append_jsonl, iso_utc, read_jsonl, utc_now
from common.settings import Settings, load_settings

log = logging.getLogger("loaders.trips")


def object_name(month: str) -> str:
    return f"{month}-citibike-tripdata.zip"


def crc32c_b64(path: Path) -> str:
    h = google_crc32c.Checksum()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(8 << 20), b""):
            h.update(chunk)
    return base64.b64encode(h.digest()).decode()


def loaded_generations(manifest: Path) -> set[tuple[str, str]]:
    return {(r["month"], str(r["generation"])) for r in read_jsonl(manifest)}


def zip_to_parquet(zip_path: Path, out: Path, work: Path) -> tuple[list[str], int, int]:
    """Unzip every .csv (whatever its name), copy it to all-text Parquet, check row counts. Returns
    (parts, csv_rows, parquet_rows). The unzipped CSVs are deleted afterwards."""
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    try:
        with zipfile.ZipFile(zip_path) as zf:
            members = [
                m
                for m in zf.namelist()
                if m.lower().endswith(".csv") and not m.startswith("__MACOSX") and "/._" not in m
            ]
            if not members:
                raise ValueError(f"no CSV inside {zip_path.name}")
            csvs = []
            for m in members:
                target = work / Path(m).name
                with zf.open(m) as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst, 8 << 20)
                csvs.append(str(target))
        src = (
            f"read_csv({csvs!r}, all_varchar=true, header=true, union_by_name=true, "
            f"filename=true, parallel=true)"
        )
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(out.name + ".tmp")
        with duckdb.connect() as con:
            con.execute("SET memory_limit='2GB'; SET preserve_insertion_order=false;")
            csv_rows = con.execute(f"SELECT count(*) FROM {src}").fetchone()[0]
            con.execute(f"""
                COPY (SELECT * EXCLUDE (filename), regexp_extract(filename, '[^/]+$') AS _source_file FROM {src})
                TO '{tmp}' (FORMAT parquet, COMPRESSION zstd)""")
            parquet_rows = con.execute(f"SELECT count(*) FROM read_parquet('{tmp}')").fetchone()[0]
        if csv_rows != parquet_rows:
            raise ValueError(f"row mismatch: {csv_rows} CSV rows vs {parquet_rows} Parquet rows")
        os.replace(tmp, out)
        return [Path(c).name for c in csvs], csv_rows, parquet_rows
    finally:
        shutil.rmtree(work, ignore_errors=True)
        out.with_name(out.name + ".tmp").unlink(missing_ok=True)  # only left behind by a failure


def load_month(bucket, month: str, trips_dir: Path) -> str:
    """Land one month. Returns 'loaded', 'skipped' or 'missing'."""
    manifest = trips_dir / "_manifest.jsonl"
    blob = bucket.get_blob(object_name(month))
    if blob is None:
        log.warning("%s: %s not in the bucket", month, object_name(month))
        return "missing"
    generation = str(blob.generation)
    if (month, generation) in loaded_generations(manifest):
        log.info("%s: generation %s already loaded, skipped", month, generation)
        return "skipped"

    zip_path = trips_dir / "zip" / month / f"{generation}.zip"
    if not (zip_path.exists() and crc32c_b64(zip_path) == blob.crc32c):
        tmp = zip_path.with_name(zip_path.name + ".tmp")
        tmp.parent.mkdir(parents=True, exist_ok=True)
        log.info("%s: downloading %s (%.0f MB)", month, blob.name, blob.size / 1e6)
        blob.download_to_filename(str(tmp), checksum="crc32c")
        if crc32c_b64(tmp) != blob.crc32c:
            tmp.unlink(missing_ok=True)  # up to 1 GB: don't keep a corrupt download
            raise ValueError(f"{month}: crc32c mismatch after download")
        os.replace(tmp, zip_path)

    parquet = trips_dir / "parquet" / f"month={month}" / "part-0.parquet"
    parts, csv_rows, parquet_rows = zip_to_parquet(zip_path, parquet, trips_dir / "_work" / month)
    append_jsonl(
        manifest,
        {
            "month": month,
            "object": blob.name,
            "generation": generation,
            "crc32c": blob.crc32c,
            "size": blob.size,
            "zip_file": str(zip_path.relative_to(trips_dir)),
            "parts": parts,
            "csv_rows": csv_rows,
            "parquet_rows": parquet_rows,
            "loaded_at_utc": iso_utc(utc_now()),
        },
    )
    log.info("%s: loaded %d rows from %d CSV part(s)", month, parquet_rows, len(parts))
    return "loaded"


def key_available() -> bool:
    key = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")
    return bool(key) and Path(key).exists()


def run(settings: Settings) -> dict[str, str]:
    if not key_available():
        log.warning(
            "no GCS key at GOOGLE_APPLICATION_CREDENTIALS: trip history skipped (live board still works)"
        )
        return {}
    from google.cloud import storage

    bucket = storage.Client().bucket(settings.gcs_bucket)
    results = {}
    for month in settings.trip_months:
        try:
            results[month] = load_month(bucket, month, settings.raw_dir / "trips")
        except Exception as exc:  # noqa: BLE001 — a failed month is retried next time (ARCHITECTURE §3)
            log.error("%s: load failed: %s", month, exc)
            results[month] = "error"
    return results


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    print(run(load_settings()))
