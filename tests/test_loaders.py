"""M4: trips and weather land in data/raw as received; reruns add nothing (I2, I3)."""

import base64
import gzip
import zipfile
from datetime import date

import duckdb
import google_crc32c
import httpx

from common.rawio import read_jsonl
from loaders import trips, weather

CSV_HEADER = "ride_id,rideable_type,started_at,ended_at,start_station_name,start_station_id\n"


def _zip(tmp_path):
    z = tmp_path / "src.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr(
            "202604-citibike-tripdata-part1.csv",
            CSV_HEADER + "a,classic_bike,2026-04-01 08:00:00,2026-04-01 08:10:00,X,7293.10\n",
        )
        zf.writestr(
            "202604-citibike-tripdata_2.csv",
            CSV_HEADER + "b,electric_bike,2026-04-02 09:00:00,2026-04-02 09:05:00,Y,0010\n",
        )
        zf.writestr("__MACOSX/._junk.csv", "junk")
    return z


def test_zip_to_parquet_keeps_every_csv_and_ids_as_text(tmp_path):
    out = tmp_path / "out" / "part-0.parquet"
    parts, csv_rows, pq_rows = trips.zip_to_parquet(_zip(tmp_path), out, tmp_path / "work")
    assert sorted(parts) == ["202604-citibike-tripdata-part1.csv", "202604-citibike-tripdata_2.csv"]
    assert csv_rows == pq_rows == 2
    ids = sorted(r[0] for r in duckdb.sql(f"select start_station_id from '{out}'").fetchall())
    assert ids == ["0010", "7293.10"]  # never 7293.1 or 10
    assert not (tmp_path / "work").exists()


class FakeBlob:
    def __init__(self, src):
        self.src, self.name, self.generation, self.size = (
            src,
            "202604-citibike-tripdata.zip",
            123,
            src.stat().st_size,
        )
        h = google_crc32c.Checksum(src.read_bytes())
        self.crc32c = base64.b64encode(h.digest()).decode()
        self.downloads = 0

    def download_to_filename(self, path, checksum=None):
        self.downloads += 1
        with open(path, "wb") as fh:
            fh.write(self.src.read_bytes())


class FakeBucket:
    def __init__(self, blob):
        self.blob = blob

    def get_blob(self, name):
        return self.blob if name == self.blob.name else None


def test_month_landed_once_with_zip_kept_and_manifest(tmp_path):
    blob = FakeBlob(_zip(tmp_path))
    trips_dir = tmp_path / "raw" / "trips"
    assert trips.load_month(FakeBucket(blob), "202604", trips_dir) == "loaded"
    assert (trips_dir / "zip" / "202604" / "123.zip").read_bytes() == blob.src.read_bytes()
    assert trips.load_month(FakeBucket(blob), "202604", trips_dir) == "skipped"
    assert blob.downloads == 1
    (row,) = read_jsonl(trips_dir / "_manifest.jsonl")
    assert row["csv_rows"] == row["parquet_rows"] == 2 and row["generation"] == "123"


def test_weather_archive_never_asks_beyond_today():
    calls = weather.requests_for(full=True, today=date(2026, 12, 8))
    assert [api for api, _ in calls] == ["archive", "forecast"]
    assert "start_date=2026-01-01" in calls[0][1] and "end_date=2026-12-08" in calls[0][1]
    assert "timezone=GMT" in calls[1][1] and "past_days=7" in calls[1][1]


def test_weather_response_saved_byte_for_byte(tmp_path):
    body = b'{"hourly": {"time": ["2026-12-08T00:00"]}}'
    client = httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(200, content=body)))
    rec = weather.fetch_and_save(client, "forecast", "https://x", tmp_path)
    assert gzip.decompress((tmp_path / rec["file"]).read_bytes()) == body
    assert read_jsonl(tmp_path / "_manifest.jsonl")[0]["sha256"] == rec["sha256"]
