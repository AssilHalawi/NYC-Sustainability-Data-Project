"""Check the approved snapshot, explicitly load it, or verify it. No connection by default.

Run from the project root: python -B mongodb/load.py --help
Only --load and --verify-only connect. Future API callers reuse transform_record
AFTER the existing clean_311 function; this module does not clean raw API data.
"""
import argparse
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import importlib.metadata
import json
import math
from pathlib import Path
import sqlite3
import sys
import uuid
from zoneinfo import ZoneInfo

from bson import BSON, Int64
from bson.codec_options import CodecOptions
from pymongo import MongoClient, ReplaceOne
from pymongo.errors import BulkWriteError, PyMongoError

ROOT = Path(__file__).resolve().parents[1]
NYC = ZoneInfo("America/New_York")
UTC = timezone.utc
CODEC = CodecOptions(tz_aware=True, tzinfo=UTC)
GROUPS = {
    "agency": {"agency": "code", "agency_name": "name"},
    "geography": {k: k for k in (
        "borough", "community_board", "council_district", "police_precinct", "bbl",
        "latitude", "longitude", "x_coordinate_state_plane", "y_coordinate_state_plane")},
    "address": {k: k for k in (
        "location_type", "incident_zip", "incident_address", "street_name", "cross_street_1",
        "cross_street_2", "intersection_street_1", "intersection_street_2", "address_type",
        "city", "landmark", "facility_type")},
    "park": {k: k for k in ("park_facility_name", "park_borough")},
    "road": {k: k for k in ("bridge_highway_name", "bridge_highway_direction", "road_ramp", "bridge_highway_segment")},
    "quality": {k: k for k in ("input_invalid", "closed_before_created", "resolution_before_created", "status_date_conflict", "zip_format_invalid")},
}
DATES = {"created_date": "created", "closed_date": "closed", "resolution_action_updated_date": "resolution_updated", "due_date": "due"}
TOP = ("district_key", "request_kind", "status", "resolution_description", "closure_duration_hours", "open_data_channel_type")
NUMBERS = {"latitude", "longitude", "x_coordinate_state_plane", "y_coordinate_state_plane", "closure_duration_hours"}
DERIVED = {"district_key", "request_kind", "closure_duration_hours", *GROUPS["quality"]}
ALLOWED = {"unique_key", "complaint_type", "descriptor", "descriptor_2", "location", *TOP, *DATES}
ALLOWED.update(k for fields in GROUPS.values() for k in fields)
SOURCE_FIELDS = ALLOWED - DERIVED - {"due_date", "facility_type"}
EXPECTED = {"records": 1051360, "adverse_complaint": 962529, "service_demand": 88124,
            "mixed_or_unspecified": 707, "unassigned_districts": 15990, "missing_coordinate_pairs": 12831}


class DataError(ValueError):
    """Messages contain field names/locations, never source values or credentials."""


def read_schema():
    """Read the same JSON literal that schema.js applies; no duplicate validator."""
    text = (ROOT / "mongodb/schema.js").read_text(encoding="utf-8")
    schema, _ = json.JSONDecoder().raw_decode(text.split("const requestSchema = ", 1)[1])
    return schema


def local_to_utc(value):
    """Return (BSON-compatible UTC datetime, exception name). Never guess DST fold.

    Both folds must round-trip through UTC. Two distinct valid instants mean an
    ambiguous clock time; zero valid instants mean a nonexistent clock time.
    """
    if value is None:
        return None, None
    if not isinstance(value, str):
        raise DataError("timestamp_not_string")
    try:
        local = datetime.fromisoformat(value)
    except ValueError:
        return None, "invalid_local_timestamp"
    if local.tzinfo is not None:
        utc = local.astimezone(UTC)
    else:
        candidates = set()
        for fold in (0, 1):
            candidate = local.replace(tzinfo=NYC, fold=fold).astimezone(UTC)
            if candidate.astimezone(NYC).replace(tzinfo=None) == local:
                candidates.add(candidate)
        if len(candidates) != 1:
            return None, "ambiguous_local_timestamp" if candidates else "nonexistent_local_timestamp"
        utc = candidates.pop()
    # BSON Date has millisecond precision; the complete local string is retained.
    return utc.replace(microsecond=(utc.microsecond // 1000) * 1000), None


def valid_point(value):
    if not isinstance(value, dict) or set(value) != {"type", "coordinates"} or value["type"] != "Point":
        return False
    pair = value["coordinates"]
    return (isinstance(pair, list) and len(pair) == 2
            and all(type(v) in (int, float) and math.isfinite(v) for v in pair)
            and -180 <= pair[0] <= 180 and -90 <= pair[1] <= 90)


def transform_record(record, source_file, line_number):
    """Map ONE cleaned, JSON-compatible record without mutation or field loss.

    Returns (document, exception list). Caller supplies traceable source evidence.
    Unknown fields fail closed so future API changes require an explicit mapping.
    """
    if not isinstance(record, dict):
        raise DataError("record_not_object")
    if set(record) - ALLOWED:
        raise DataError("unexpected_fields:" + ",".join(sorted(set(record) - ALLOWED)))
    if not (DERIVED | {"unique_key"}).issubset(record):
        raise DataError("required_cleaned_fields_missing")
    if not isinstance(record["unique_key"], str) or not record["unique_key"].strip():
        raise DataError("missing_or_nonstring_unique_key")
    if not isinstance(source_file, str) or not source_file or type(line_number) is not int or line_number < 1:
        raise DataError("invalid_source_reference")
    for key, value in record.items():
        if key in GROUPS["quality"]:
            if type(value) is not bool:
                raise DataError("nonboolean_flag:" + key)
        elif key in NUMBERS:
            if value is not None and (type(value) not in (int, float) or not math.isfinite(value)):
                raise DataError("invalid_number:" + key)
        elif key != "location" and value is not None and not isinstance(value, str):
            raise DataError("nonstring_source_field:" + key)
    schema = SCHEMA
    if record["district_key"] not in schema["properties"]["district_key"]["enum"]:
        raise DataError("invalid_district_key")
    if record["request_kind"] not in schema["properties"]["request_kind"]["enum"]:
        raise DataError("invalid_request_kind")
    doc = {"_id": record["unique_key"]}
    for key in TOP:
        if key in record:
            doc[key] = float(record[key]) if key in NUMBERS and record[key] is not None else record[key]
    for group, fields in GROUPS.items():
        doc[group] = {dest: (float(record[key]) if key in NUMBERS and record[key] is not None else record[key])
                      for key, dest in fields.items() if key in record}
    doc["problem"] = {"descriptors": [{"level": level, "value": record[key]}
                                     for level, key in ((1, "descriptor"), (2, "descriptor_2")) if key in record]}
    if "complaint_type" in record:
        doc["problem"]["complaint_type"] = record["complaint_type"]
    doc["dates"] = {}
    issues = []
    for key, name in DATES.items():
        if key in record:
            utc, issue = local_to_utc(record[key])
            doc["dates"][name + "_local"] = record[key]
            doc["dates"][name + "_utc"] = utc
            if issue:
                issues.append({"field": key, "issue": issue})
    if "location" in record:
        point = record["location"]
        if point is None or valid_point(point):
            doc["geography"]["location"] = point
        else:
            doc["geography"]["location_invalid_source"] = point
            issues.append({"field": "location", "issue": "malformed_geojson_retained"})
    doc["source"] = {"file": source_file, "line": Int64(line_number)}
    if reconstruct_record(doc) != record:
        raise DataError("field_mapping_roundtrip_failed")
    return doc, issues


def reconstruct_record(doc):
    """Undo the mapping to check original keys, nulls and retained values."""
    record = {"unique_key": doc["_id"]}
    record.update({k: doc[k] for k in TOP if k in doc})
    for group, fields in GROUPS.items():
        record.update({key: doc[group][dest] for key, dest in fields.items() if dest in doc[group]})
    if "complaint_type" in doc["problem"]:
        record["complaint_type"] = doc["problem"]["complaint_type"]
    for item in doc["problem"]["descriptors"]:
        key = {1: "descriptor", 2: "descriptor_2"}[item["level"]]
        if key in record:
            raise DataError("repeated_descriptor_level")
        record[key] = item["value"]
    record.update({key: doc["dates"][name + "_local"] for key, name in DATES.items() if name + "_local" in doc["dates"]})
    geo = doc["geography"]
    if "location_invalid_source" in geo:
        if "location" in geo:
            raise DataError("conflicting_location_representations")
        record["location"] = geo["location_invalid_source"]
    elif "location" in geo:
        record["location"] = geo["location"]
    return record


def strict_pairs(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise DataError("duplicate_json_field")
        obj[key] = value
    return obj


def reject_constant(value):
    raise DataError("nonfinite_json_number")


def source_records(path, partition):
    """Stream immutable bytes; verify the complete file at end of each pass."""
    digest = hashlib.sha256()
    count = 0
    with path.open("rb", buffering=1024 * 1024) as handle:
        for count, raw in enumerate(handle, 1):
            digest.update(raw)
            try:
                record = json.loads(raw, object_pairs_hook=strict_pairs, parse_constant=reject_constant)
            except (ValueError, UnicodeError) as exc:
                raise DataError(f"invalid_json:{path.name}:{count}:{type(exc).__name__}") from None
            yield count, record
    if count != partition["rows"] or digest.hexdigest() != partition["sha256"] or path.stat().st_size != partition["bytes"]:
        raise DataError("source_count_or_hash_mismatch:" + path.name)


def emit(path, value):
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(value, sort_keys=True) + "\n")


def save_json(path, value):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(path)


def preflight(partitions, output):
    """All records checked BEFORE connection. IDs use a bounded disk index."""
    counts, fields, issue_counts, flags = Counter(), set(), Counter(), Counter()
    scratch = ROOT / ".cache/mongodb" / (output.name + "-ids.sqlite")
    scratch.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(scratch)) as ids:
        ids.execute("PRAGMA cache_size=-8192")  # About 8 MiB; not a million-ID Python set.
        ids.execute("CREATE TABLE ids (id TEXT PRIMARY KEY, file TEXT, line INTEGER) WITHOUT ROWID")
        for part in partitions:
            path = ROOT / "data/clean/service_requests" / (part["month"] + ".jsonl")
            relative = path.relative_to(ROOT).as_posix()
            for line, record in source_records(path, part):
                try:
                    doc, issues = transform_record(record, relative, line)
                    # Exercise actual BSON encoding, millisecond dates and decoding.
                    decoded = BSON(BSON.encode(doc)).decode(codec_options=CODEC)
                    if decoded != doc or reconstruct_record(decoded) != record:
                        raise DataError("bson_roundtrip_failed")
                    ids.execute("INSERT INTO ids VALUES (?,?,?)", (doc["_id"], relative, line))
                except sqlite3.IntegrityError:
                    first = ids.execute("SELECT file,line FROM ids WHERE id=?", (doc["_id"],)).fetchone()
                    emit(output / "events.jsonl", {"event": "duplicate_input_id", "id": doc["_id"], "file": relative, "line": line, "first_file": first[0], "first_line": first[1]})
                    raise DataError("duplicate_input_id") from None
                except (DataError, OverflowError) as exc:
                    emit(output / "events.jsonl", {"event": "mapping_error", "file": relative, "line": line, "error": str(exc) if isinstance(exc, DataError) else type(exc).__name__})
                    raise
                fields.update(record)
                counts["records"] += 1
                counts[record["request_kind"]] += 1
                counts["unassigned_districts"] += record["district_key"] is None
                counts["missing_coordinate_pairs"] += record.get("latitude") is None or record.get("longitude") is None
                counts["valid_geojson_points"] += valid_point(record.get("location"))
                counts["null_or_absent_geojson"] += record.get("location") is None
                counts["nonmissing_closure_durations"] += record["closure_duration_hours"] is not None
                flags.update({key: int(value) for key, value in doc["quality"].items()})
                for issue in issues:
                    issue_counts[issue["field"] + ":" + issue["issue"]] += 1
                    emit(output / "exceptions.jsonl", {"id": doc["_id"], "file": relative, "line": line, **issue})
            ids.commit()
            emit(output / "events.jsonl", {"event": "partition_checked", "file": relative, "rows": part["rows"], "sha256": part["sha256"]})
            print("Checked", part["month"], part["rows"], flush=True)
    # This is disposable duplicate-check cache, not source or execution evidence.
    scratch.unlink()
    differences = {k: {"expected": v, "actual": counts[k]} for k, v in EXPECTED.items() if counts[k] != v}
    if fields != SOURCE_FIELDS | DERIVED:
        differences["field_union"] = {"missing": sorted((SOURCE_FIELDS | DERIVED) - fields), "unexpected": sorted(fields - (SOURCE_FIELDS | DERIVED))}
    result = {"counts": dict(counts), "source_fields": sorted(fields - DERIVED), "derived_fields": sorted(fields & DERIVED),
              "quality_flags": dict(flags), "exceptions": dict(issue_counts), "discrepancies": differences,
              "all_records_mapping_and_bson_roundtrip_passed": True}
    save_json(output / "preflight.json", result)
    if differences:
        raise DataError("snapshot_expectations_failed:see_preflight.json")
    return result


def write_batch(collection, documents, output):
    """Ordered writes may partly commit. Never mark a failed batch successful."""
    try:
        result = collection.bulk_write([ReplaceOne({"_id": d["_id"]}, d, upsert=True) for d in documents], ordered=True)
    except BulkWriteError as exc:
        detail = exc.details
        emit(output / "events.jsonl", {"event": "batch_failed", "first": documents[0]["source"], "last": documents[-1]["source"],
             "matched": detail.get("nMatched"), "upserted": detail.get("nUpserted"),
             "write_errors": [{"index": e.get("index"), "code": e.get("code")} for e in detail.get("writeErrors", [])],
             "write_concern_codes": [e.get("code") for e in detail.get("writeConcernErrors", [])]})
        raise DataError("batch_partially_written:rerun_after_fix") from None
    except PyMongoError as exc:
        emit(output / "events.jsonl", {"event": "batch_outcome_uncertain", "error_type": type(exc).__name__, "first": documents[0]["source"], "last": documents[-1]["source"]})
        raise DataError("batch_outcome_uncertain:rerun_after_fix") from None
    if not result.acknowledged or result.matched_count + result.upserted_count != len(documents):
        raise DataError("batch_acknowledgement_mismatch")
    # A progress receipt, not permission to skip unverified earlier records.
    emit(output / "events.jsonl", {"event": "batch_acknowledged", "last": documents[-1]["source"], "rows": len(documents),
                                  "matched": result.matched_count, "modified": result.modified_count, "upserted": result.upserted_count})


def compare_batch(collection, documents):
    actual = {d["_id"]: d for d in collection.find({"_id": {"$in": [d["_id"] for d in documents]}})}
    for expected in documents:
        if actual.get(expected["_id"]) != expected:
            raise DataError("database_document_mismatch:" + expected["_id"])


def process_database(collection, partitions, output, batch_size, write=False):
    """A separate full read-back pass proves every expected document's equality."""
    count = 0
    for part in partitions:
        path = ROOT / "data/clean/service_requests" / (part["month"] + ".jsonl")
        batch = []
        for line, record in source_records(path, part):
            doc, _ = transform_record(record, path.relative_to(ROOT).as_posix(), line)
            batch.append(doc)
            if len(batch) == batch_size:
                write_batch(collection, batch, output) if write else compare_batch(collection, batch)
                count += len(batch)
                batch = []
        if batch:
            write_batch(collection, batch, output) if write else compare_batch(collection, batch)
            count += len(batch)
        print("Loaded" if write else "Verified", part["month"], flush=True)
    if not write and collection.count_documents({}) != count:
        raise DataError("database_count_mismatch:extra_or_missing_documents")
    return count


def checked_collection(client, database, name):
    info = list(client[database].list_collections(filter={"name": name}))
    if len(info) != 1:
        raise DataError("collection_missing:run_schema.js_first")
    options = info[0]["options"]
    if (options.get("validator") != {"$jsonSchema": SCHEMA}
            or options.get("validationLevel", "strict") != "strict"
            or options.get("validationAction", "error") != "error"):
        raise DataError("validator_mismatch:review_and_run_schema.js")
    return client[database].get_collection(name, codec_options=CODEC)


SCHEMA = read_schema()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check-only", action="store_true", help="Default: full file checks, no MongoDB connection")
    mode.add_argument("--load", action="store_true", help="Explicitly connect, upsert and read back every document")
    mode.add_argument("--verify-only", action="store_true", help="Connect and compare all documents; no writes")
    parser.add_argument("--uri", default="mongodb://localhost:27017")
    parser.add_argument("--database", default="nyc_waste_management")
    parser.add_argument("--collection", default="service_requests")
    parser.add_argument("--batch-size", type=int, default=1000)
    args = parser.parse_args()
    if not 1 <= args.batch_size <= 10000:
        parser.error("batch-size must be between 1 and 10000")
    mode_name = "load" if args.load else "verify" if args.verify_only else "check"
    output = ROOT / "mongodb/outputs" / (datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + mode_name + "-" + uuid.uuid4().hex[:6])
    output.mkdir(parents=True)
    report = {"started_utc": datetime.now(UTC).isoformat(), "mode": mode_name, "status": "running",
              "python": sys.version, "pymongo": importlib.metadata.version("pymongo"), "tzdata": importlib.metadata.version("tzdata"),
              "timezone": "America/New_York", "batch_size": args.batch_size, "database": args.database, "collection": args.collection,
              "command": ["python", "-B", "mongodb/load.py", "--" + ("verify-only" if args.verify_only else "load" if args.load else "check-only"),
                          "--batch-size", str(args.batch_size), "--database", args.database, "--collection", args.collection],
              "connection_uri_logged": False, "connection_attempted": False}
    client = None
    try:
        manifest_path = ROOT / "data/clean/manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        partitions = manifest["311"]["partitions"]
        months = [p["month"] for p in partitions]
        actual_files = {p.name for p in (ROOT / "data/clean/service_requests").glob("*.jsonl")}
        if len(partitions) != 58 or len(set(months)) != 58 or actual_files != {m + ".jsonl" for m in months}:
            raise DataError("partition_inventory_mismatch")
        # Only manifest-listed month filenames are accepted; no path traversal.
        if any(len(m) != 7 or m[4] != "-" or not (m[:4] + m[5:]).isdigit() for m in months):
            raise DataError("invalid_manifest_month")
        report["partitions"] = partitions
        report["code_and_manifest_sha256"] = {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                                               for p in (Path(__file__), ROOT / "mongodb/schema.js", manifest_path)}
        save_json(output / "run.json", report)
        report["preflight"] = preflight(partitions, output)
        if args.load or args.verify_only:
            report["connection_attempted"] = True
            save_json(output / "run.json", report)
            client = MongoClient(args.uri, serverSelectionTimeoutMS=10000, connectTimeoutMS=10000, retryWrites=False)
            report["server_version"] = client.server_info()["version"]
            report["server_address"] = list(client.address)
            collection = checked_collection(client, args.database, args.collection)
            if args.load:
                report["written_or_matched"] = process_database(collection, partitions, output, args.batch_size, write=True)
            report["verified_exact_documents"] = process_database(collection, partitions, output, args.batch_size)
        report["status"] = "success"
    except Exception as exc:
        report["status"] = "failed"
        # PyMongo errors may contain full documents/URIs: retain only safe codes.
        report["error"] = str(exc) if isinstance(exc, DataError) else type(exc).__name__
        print("Stopped:", report["error"], file=sys.stderr)
    finally:
        if client is not None:
            client.close()
        report["finished_utc"] = datetime.now(UTC).isoformat()
        save_json(output / "run.json", report)
    print("Evidence:", output.relative_to(ROOT).as_posix(), flush=True)
    return 0 if report["status"] == "success" else 1


if __name__ == "__main__":
    raise SystemExit(main())
