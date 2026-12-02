"""Saved execution evidence. Tests only fixtures and an explicitly isolated server.

python -B mongodb/outputs/test_phase3.py offline
python -B mongodb/outputs/test_phase3.py isolated
python -B mongodb/outputs/test_phase3.py protect-before
python -B mongodb/outputs/test_phase3.py protect-after
"""
import copy
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import socket
import time
import unittest
import uuid
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "mongodb/outputs"
spec = importlib.util.spec_from_file_location("mongo_load", ROOT / "mongodb/load.py")
load = importlib.util.module_from_spec(spec)
spec.loader.exec_module(load)


def actual_record():
    with (ROOT / "data/clean/service_requests/2026-10.jsonl").open(encoding="utf-8") as handle:
        return json.loads(next(handle))


def document(key="fixture"):
    record = actual_record()
    record["unique_key"] = key
    return load.transform_record(record, "synthetic-fixture", 1)[0]


class Offline(unittest.TestCase):
    def test_actual_record_and_bson(self):
        record = actual_record()
        original = copy.deepcopy(record)
        doc, issues = load.transform_record(record, "data/clean/service_requests/2026-10.jsonl", 1)
        self.assertEqual(record, original)
        self.assertEqual(load.reconstruct_record(doc), record)
        self.assertEqual(len(record), 47)
        self.assertEqual(issues, [])
        self.assertEqual(doc["dates"]["created_utc"], datetime(2026, 10, 1, 5, 31, 30, tzinfo=timezone.utc))
        decoded = load.BSON(load.BSON.encode(doc)).decode(codec_options=load.CODEC)
        self.assertEqual(decoded, doc)
        self.assertIsInstance(doc["source"]["line"], load.Int64)
        self.assertEqual(doc["closure_duration_hours"], record["closure_duration_hours"])

    def test_missing_and_null_are_distinct(self):
        record = actual_record()
        record.pop("descriptor_2")
        record.pop("landmark")
        record["district_key"] = None
        record["closed_date"] = None
        record["closure_duration_hours"] = None
        record["latitude"] = None
        record["longitude"] = None
        record["location"] = None
        doc, _ = load.transform_record(record, "fixture", 1)
        self.assertEqual(load.reconstruct_record(doc), record)
        self.assertEqual(len(doc["problem"]["descriptors"]), 1)
        self.assertNotIn("landmark", doc["address"])
        self.assertIsNone(doc["dates"]["closed_utc"])
        self.assertIsNone(doc["geography"]["location"])

    def test_two_descriptors_retain_level_and_equal_values(self):
        record = actual_record()
        record["descriptor_2"] = record["descriptor"]
        doc, _ = load.transform_record(record, "fixture", 1)
        self.assertEqual([d["level"] for d in doc["problem"]["descriptors"]], [1, 2])
        self.assertEqual(load.reconstruct_record(doc), record)

    def test_date_policy(self):
        for local, expected in (
            ("2022-01-01T02:21:00.000", "2022-01-01T07:21:00+00:00"),
            ("2026-10-01T01:31:30.000", "2026-10-01T05:31:30+00:00"),
            ("2026-10-01T01:31:30-04:00", "2026-10-01T05:31:30+00:00"),
            ("2022-03-01T00:00:00.123456", "2022-03-01T05:00:00.123000+00:00"),
        ):
            utc, issue = load.local_to_utc(local)
            self.assertEqual(utc.isoformat(), expected)
            self.assertIsNone(issue)
        for local, issue in (
            ("2022-11-06T01:30:00", "ambiguous_local_timestamp"),
            ("2022-03-13T02:30:00", "nonexistent_local_timestamp"),
            ("not-a-date", "invalid_local_timestamp"),
        ):
            self.assertEqual(load.local_to_utc(local), (None, issue))
        self.assertEqual(load.local_to_utc(None), (None, None))

    def test_malformed_geojson_retained(self):
        for malformed in ("bad-point", {"type": "Point", "coordinates": [181, 40]},
                          {"type": "Point", "coordinates": [True, 40]}, {"type": "LineString", "coordinates": []}):
            record = actual_record()
            record["location"] = malformed
            doc, issues = load.transform_record(record, "fixture", 1)
            self.assertEqual(doc["geography"]["location_invalid_source"], malformed)
            self.assertNotIn("location", doc["geography"])
            self.assertEqual(load.reconstruct_record(doc), record)
            self.assertEqual(issues[0]["issue"], "malformed_geojson_retained")

    def test_invalid_fields_fail(self):
        for key, value in (("new_api_field", "unexpected"), ("unique_key", None),
                           ("input_invalid", 1), ("latitude", "40"), ("district_key", "QUEENS-99")):
            record = actual_record()
            record[key] = value
            with self.assertRaises(load.DataError):
                load.transform_record(record, "fixture", 1)
        with self.assertRaises(load.DataError):
            json.loads('{"a":1,"a":2}', object_pairs_hook=load.strict_pairs)

    def test_future_optional_fields(self):
        record = actual_record()
        record["due_date"] = "2027-01-01T12:00:00.000"
        record["facility_type"] = None
        record["request_kind"] = "unclassified_review"
        doc, _ = load.transform_record(record, "future-cleaned-fixture", 1)
        self.assertEqual(load.reconstruct_record(doc), record)
        self.assertIsInstance(doc["dates"]["due_utc"], datetime)

    def test_future_record_uses_existing_cleaner(self):
        cleaner_spec = importlib.util.spec_from_file_location("existing_cleaners", ROOT / "cleaning/cleaning_functions.py")
        cleaners = importlib.util.module_from_spec(cleaner_spec)
        cleaner_spec.loader.exec_module(cleaners)
        raw = {"unique_key":"SYNTHETIC-FUTURE", "agency":"DSNY", "agency_name":"Department of Sanitation",
               "complaint_type":"Illegal Dumping", "descriptor":"Removal Request", "status":"Closed",
               "borough":"BROOKLYN", "community_board":"13 BROOKLYN", "incident_zip":"00123",
               "created_date":"2027-01-01T12:00:00", "closed_date":"2027-01-02T12:00:00",
               "due_date":"2027-01-03T12:00:00"}
        frame = cleaners.clean_311(raw)
        record = json.loads(frame.to_json(orient="records",date_format="iso",double_precision=15))[0]
        doc, issues = load.transform_record(record,"synthetic-future-api-fixture",1)
        self.assertEqual(issues, [])
        self.assertEqual(load.reconstruct_record(doc), record)
        self.assertEqual(doc["address"]["incident_zip"],"00123")
        self.assertEqual(doc["district_key"],"BROOKLYN-13")
        self.assertEqual(doc["closure_duration_hours"],24.0)

    def test_disk_duplicate_detection_and_hash_mismatch(self):
        fixture = OUT / "duplicate_fixture"
        folder = fixture / "data/clean/service_requests"
        folder.mkdir(parents=True, exist_ok=True)
        record = actual_record()
        record.update(unique_key="SYNTHETIC-DUPLICATE")
        for field in ("incident_address", "street_name", "cross_street_1", "cross_street_2", "intersection_street_1", "intersection_street_2", "landmark", "bbl"):
            record[field] = "SYNTHETIC"
        path = folder / "2000-01.jsonl"
        content = ((json.dumps(record) + "\n") * 2).encode()
        path.write_bytes(content)
        part = {"month": "2000-01", "rows": 2, "bytes": len(content), "sha256": hashlib.sha256(content).hexdigest()}
        receipt = fixture / ("duplicate_run_" + uuid.uuid4().hex[:8])
        receipt.mkdir(exist_ok=True)
        with patch.object(load, "ROOT", fixture):
            with self.assertRaisesRegex(load.DataError, "duplicate_input_id"):
                load.preflight([part], receipt)
        events = [json.loads(x) for x in (receipt / "events.jsonl").read_text().splitlines()]
        self.assertEqual(events[-1]["event"], "duplicate_input_id")
        bad_part = dict(part, sha256="0" * 64)
        with self.assertRaisesRegex(load.DataError, "hash_mismatch"):
            list(load.source_records(path, bad_part))

    def test_successful_preflight_closes_duplicate_cache(self):
        fixture = OUT / ("preflight_fixture_" + uuid.uuid4().hex[:8])
        folder = fixture / "data/clean/service_requests"
        folder.mkdir(parents=True)
        record = actual_record()
        record["unique_key"] = "SYNTHETIC-PREFLIGHT"
        for field in ("incident_address", "street_name", "cross_street_1", "cross_street_2", "intersection_street_1", "intersection_street_2", "landmark", "bbl"):
            record[field] = "SYNTHETIC"
        content = (json.dumps(record) + "\n").encode()
        (folder / "2000-01.jsonl").write_bytes(content)
        part = {"month":"2000-01","rows":1,"bytes":len(content),"sha256":hashlib.sha256(content).hexdigest()}
        receipt = fixture / "success"
        receipt.mkdir()
        expected = {"records":1,"adverse_complaint":1,"service_demand":0,"mixed_or_unspecified":0,"unassigned_districts":0,"missing_coordinate_pairs":0}
        with patch.object(load, "ROOT", fixture), patch.object(load, "EXPECTED", expected):
            report = load.preflight([part], receipt)
        self.assertEqual(report["discrepancies"], {})
        self.assertFalse((fixture / ".cache/mongodb/success-ids.sqlite").exists())

    def test_schema_javascript_branches(self):
        # Execute the exact file in Node with a small mongosh API stand-in.
        # Real server validation is tested independently on the isolated server.
        js = r'''
const fs = require('fs'), vm = require('vm');
const code = fs.readFileSync(process.argv[1], 'utf8');
const results=[];
for (const [existing, invalid, outcome] of [
 [false,0,'success'],[true,0,'success'],[true,1,'success'],
 [false,0,'failure'],[true,0,'failure'],
 [false,0,'null'],[true,0,'null'],
 [false,0,'undefined'],[true,0,'undefined'],
 [false,0,'throw'],[true,0,'throw']]) {
 const calls=[], messages=[];
 const commandResult=()=>{
  if(outcome==='throw')throw Error('synthetic command exception');
  if(outcome==='null')return null;
  if(outcome==='undefined')return undefined;
  return outcome==='success'?{ok:1}:{ok:0,errmsg:'synthetic command failure'};
 };
 const projectDb={getCollectionNames:()=>existing?['service_requests']:[],
  service_requests:{countDocuments:(query)=>{calls.push(['count',query]);return invalid;}},
  createCollection:(name,options)=>{calls.push(['create',name,options]);return commandResult();},
  runCommand:(command)=>{calls.push(['command',command]);return commandResult();}};
 const context={db:{getSiblingDB:(name)=>{if(name!=='nyc_waste_management')throw Error('wrong db');return projectDb;}},
  print:(message)=>messages.push(message)}; // Deliberately no assert global.
 let failed=false, error=null;
 try {vm.runInNewContext(code,context);} catch(e) {failed=true;error=e.message;}
 results.push({existing,invalid,outcome,failed,error,calls,messages});
}
console.log(JSON.stringify(results));
'''
        result = subprocess.run(["node", "-e", js, str(ROOT / "mongodb/schema.js")], capture_output=True, text=True, check=True)
        branches = json.loads(result.stdout)
        self.assertEqual(branches[0]["calls"][0][2]["validator"], {"$jsonSchema": load.SCHEMA})
        self.assertEqual(branches[1]["calls"][-1][1]["collMod"], "service_requests")
        self.assertTrue(branches[2]["failed"])
        self.assertEqual(len(branches[2]["calls"]), 1)
        for branch in branches:
            expected_failure = branch["invalid"] != 0 or branch["outcome"] != "success"
            self.assertEqual(branch["failed"], expected_failure)
            self.assertEqual(len(branch["messages"]), 0 if expected_failure else 1)
            if branch["outcome"] == "failure":
                self.assertIn("synthetic command failure", branch["error"])
            if branch["outcome"] == "throw":
                self.assertEqual(branch["error"], "synthetic command exception")
            command = branch["calls"][-1]
            if command[0] in ("create", "command"):
                options = command[2] if command[0] == "create" else command[1]
                self.assertEqual(options["validator"], {"$jsonSchema":load.SCHEMA})
                self.assertEqual(options["validationLevel"], "strict")
                self.assertEqual(options["validationAction"], "error")
        load.save_json(OUT / "schema_js_branches.json", branches)


class Isolated(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = load.MongoClient("mongodb://127.0.0.1:55433", serverSelectionTimeoutMS=5000)
        options = cls.client.admin.command("getCmdLineOpts")["parsed"]
        dbpath = Path(options["storage"]["dbPath"]).resolve()
        assert dbpath.is_relative_to(ROOT / ".cache/mongodb"), "Refuse non-project server"
        assert options["net"]["port"] == 55433, "Refuse actual MongoDB port"
        cls.db = cls.client.phase3_fixture_tests
        cls.collection = cls.db.get_collection("requests", codec_options=load.CODEC)
        cls.db.create_collection("requests", validator={"$jsonSchema": load.SCHEMA}, validationLevel="strict", validationAction="error")

    @classmethod
    def tearDownClass(cls):
        # Only the explicitly guarded synthetic fixture database is removed.
        cls.client.drop_database("phase3_fixture_tests")
        cls.client.close()

    def setUp(self):
        self.collection.delete_many({})

    def test_schema_rejections(self):
        mutations = [lambda d:d.update(_id=7), lambda d:d.update(unexpected=1),
                     lambda d:d["quality"].update(input_invalid="false"),
                     lambda d:d["dates"].update(created_utc="2026-10-01"),
                     lambda d:d.update(district_key="QUEENS-99"),
                     lambda d:d["problem"]["descriptors"][0].update(level=3),
                     lambda d:d["source"].update(line=1),
                     lambda d:d["geography"].update(location={"type":"Point","coordinates":[181.0,40.0]})]
        for mutate in mutations:
            doc = document()
            mutate(doc)
            with self.assertRaises(load.PyMongoError):
                self.collection.insert_one(doc)
        self.assertEqual(self.collection.count_documents({}), 0)

    def test_nulls_flags_and_bad_geo_allowed(self):
        record = actual_record()
        record.update(unique_key="null-fixture", district_key=None, latitude=None, longitude=None,
                      location=None, closed_date=None, closure_duration_hours=None, status_date_conflict=True)
        doc, _ = load.transform_record(record, "fixture", 1)
        self.collection.insert_one(doc)
        self.assertEqual(self.collection.find_one({"_id":doc["_id"]}), doc)
        record.update(unique_key="malformed-fixture", location={"bad":"source-point"})
        malformed, _ = load.transform_record(record, "fixture", 2)
        self.collection.insert_one(malformed)
        self.assertEqual(self.collection.find_one({"_id":malformed["_id"]}), malformed)

    def test_duplicates_rerun_and_correction(self):
        doc = document("duplicate-test")
        load.write_batch(self.collection, [doc], OUT)
        with self.assertRaises(load.PyMongoError):
            self.collection.insert_one(doc)
        load.write_batch(self.collection, [doc], OUT)
        doc["resolution_description"] = "SYNTHETIC CORRECTION"
        load.write_batch(self.collection, [doc], OUT)
        load.compare_batch(self.collection, [doc])
        self.assertEqual(self.collection.count_documents({}), 1)
        self.assertEqual([i["name"] for i in self.collection.list_indexes()], ["_id_"])

    def test_partial_batch_failure_and_restart(self):
        docs = [document("batch-" + str(i)) for i in range(3)]
        broken = copy.deepcopy(docs)
        broken[1]["request_kind"] = "INVALID-FIXTURE"
        with self.assertRaisesRegex(load.DataError, "batch_partially_written"):
            load.write_batch(self.collection, broken, OUT)
        self.assertEqual(self.collection.count_documents({}), 1)
        self.assertIsNone(self.collection.find_one({"_id":"batch-2"}))
        load.write_batch(self.collection, docs, OUT)
        load.compare_batch(self.collection, docs)
        self.assertEqual(self.collection.count_documents({}), 3)

    def test_uncertain_network_batch_is_not_acknowledged(self):
        class FailedCollection:
            def bulk_write(self, *args, **kwargs):
                raise load.PyMongoError("SYNTHETIC sensitive details must not be logged")
        with self.assertRaisesRegex(load.DataError, "batch_outcome_uncertain"):
            load.write_batch(FailedCollection(), [document()], OUT)

    def test_collection_guard_and_real_validator_query(self):
        with self.assertRaisesRegex(load.DataError, "collection_missing"):
            load.checked_collection(self.client, "phase3_fixture_tests", "missing")
        self.db.create_collection("unvalidated")
        with self.assertRaisesRegex(load.DataError, "validator_mismatch"):
            load.checked_collection(self.client, "phase3_fixture_tests", "unvalidated")
        doc = document("validator-query")
        self.collection.insert_one(doc)
        self.assertEqual(self.collection.count_documents({"$nor":[{"$jsonSchema":load.SCHEMA}]}), 0)
        self.db.command({"collMod":"requests","validator":{"$jsonSchema":load.SCHEMA},"validationLevel":"strict","validationAction":"error"})
        self.assertEqual(load.checked_collection(self.client, "phase3_fixture_tests", "requests").count_documents({}), 1)


def protected_hashes():
    paths = [ROOT / p for p in json.loads((ROOT / "data/clean/manifest.json").read_text())["raw_hashes"]]
    paths += list((ROOT / "data/clean").rglob("*.jsonl"))
    paths += [ROOT / "data/clean/waste_tonnage.csv", ROOT / "data/clean/recycling_bins.csv", ROOT / "data/clean/manifest.json"]
    paths += [p for p in (ROOT / "sql").rglob("*") if p.is_file()]
    result = {}
    for path in paths:
        h = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda:handle.read(1024*1024), b""):
                h.update(chunk)
        result[path.relative_to(ROOT).as_posix()] = h.hexdigest()
    return result


if __name__ == "__main__":
    mode = sys.argv[1]
    load.emit(OUT / "test_commands.jsonl", {"utc":datetime.now(timezone.utc).isoformat(), "command":["python","-B","mongodb/outputs/test_phase3.py",mode]})
    if mode == "start-server":
        # Fail if anything already owns the test port; do not connect to it.
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 55433))
        dbpath = ROOT / ".cache/mongodb/test-db"
        dbpath.mkdir(parents=True, exist_ok=True)
        command = ["C:/Program Files/MongoDB/Server/9.0/bin/mongod.exe", "--dbpath",str(dbpath),
                   "--port","55433","--bind_ip","127.0.0.1","--logpath",str(OUT / "isolated_server.log"),
                   "--logappend","--wiredTigerCacheSizeGB","0.25"]
        load.save_json(OUT / "server_command.json", {"command":command,"actual_port_never_used":27017})
        with (OUT / "server_startup.log").open("a") as log:
            process = subprocess.Popen(command,cwd=ROOT,stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW)
        load.save_json(OUT / "server_process.json", {"pid":process.pid})
        for _ in range(20):
            if process.poll() is not None:
                raise RuntimeError("Isolated server exited; see server_startup.log")
            try:
                with socket.create_connection(("127.0.0.1",55433),timeout=0.5):
                    break
            except OSError:
                time.sleep(0.5)
        else:
            raise RuntimeError("Isolated server did not become ready")
        print("Started isolated server",process.pid,"on 127.0.0.1:55433")
    elif mode == "init-project":
        client = load.MongoClient("mongodb://127.0.0.1:55433", serverSelectionTimeoutMS=3000)
        options = client.admin.command("getCmdLineOpts")["parsed"]
        assert Path(options["storage"]["dbPath"]).resolve().is_relative_to(ROOT / ".cache/mongodb")
        assert options["net"]["port"] == 55433
        database = client.nyc_waste_management
        database.create_collection("service_requests", validator={"$jsonSchema":load.SCHEMA}, validationLevel="strict", validationAction="error")
        collection = load.checked_collection(client, "nyc_waste_management", "service_requests")
        load.save_json(OUT / "isolated_server_info.json", {"version":client.server_info()["version"],"address":list(client.address),
                       "dbpath":str(options["storage"]["dbPath"]),"indexes":list(collection.index_information())})
        client.close()
        print("Created isolated project collection with exact schema.js validator; only _id index")
    elif mode == "audit-isolated":
        client = load.MongoClient("mongodb://127.0.0.1:55433", serverSelectionTimeoutMS=3000)
        options = client.admin.command("getCmdLineOpts")["parsed"]
        assert Path(options["storage"]["dbPath"]).resolve().is_relative_to(ROOT / ".cache/mongodb")
        assert options["net"]["port"] == 55433
        successful = []
        for path in sorted(OUT.glob("*-load-*/run.json")):
            report = json.loads(path.read_text())
            if report["status"] == "success" and report.get("server_address") == ["127.0.0.1",55433]:
                successful.append((path,report))
        assert successful, "No successful full isolated load/read-back receipt"
        receipt, report = successful[-1]
        assert report["verified_exact_documents"] == load.EXPECTED["records"]
        for name,digest in report["code_and_manifest_sha256"].items():
            assert hashlib.sha256((ROOT / name).read_bytes()).hexdigest() == digest, "Executed source changed"
        collection = load.checked_collection(client,"nyc_waste_management","service_requests")
        actual = {"records":collection.count_documents({}),
                  "unassigned_districts":collection.count_documents({"district_key":None}),
                  "missing_coordinate_pairs":collection.count_documents({"$or":[{"geography.latitude":None},{"geography.longitude":None}]})}
        for kind in ("adverse_complaint","service_demand","mixed_or_unspecified"):
            actual[kind] = collection.count_documents({"request_kind":kind})
        assert actual == load.EXPECTED
        assert collection.count_documents({"$nor":[{"$jsonSchema":load.SCHEMA}]}) == 0
        assert list(collection.index_information()) == ["_id_"]
        assert len(report["preflight"]["source_fields"]) == 39
        assert len(report["preflight"]["derived_fields"]) == 8
        events = [json.loads(line) for line in (receipt.parent / "events.jsonl").read_text().splitlines()]
        acknowledged = [event for event in events if event["event"] == "batch_acknowledged"]
        assert sum(event["rows"] for event in acknowledged) == load.EXPECTED["records"]
        tests = {name:json.loads((OUT / (name + "_tests.json")).read_text()) for name in ("offline","isolated")}
        assert all(result["successful"] for result in tests.values())
        summary = {"recorded_utc":datetime.now(timezone.utc).isoformat(),"full_load_receipt":receipt.relative_to(ROOT).as_posix(),
                   "expected_counts":load.EXPECTED,"database_counts":actual,"all_expected_counts_match":True,
                   "all_1051360_documents_compared_exactly":True,"preflight":report["preflight"],
                   "server_version":report["server_version"],"server_address":report["server_address"],
                   "indexes":["_id_"],"acknowledged_batches":len(acknowledged),"tests":tests,
                   "actual_user_database_accessed":False,"source_field_count":39,"derived_field_count":8}
        load.save_json(OUT / "validation_summary.json",summary)
        client.close()
        print(json.dumps({"counts":actual,"acknowledged_batches":len(acknowledged),"tests":tests},indent=2))
    elif mode == "stop-server":
        client = load.MongoClient("mongodb://127.0.0.1:55433",serverSelectionTimeoutMS=3000)
        options = client.admin.command("getCmdLineOpts")["parsed"]
        assert Path(options["storage"]["dbPath"]).resolve().is_relative_to(ROOT / ".cache/mongodb")
        assert options["net"]["port"] == 55433
        try:
            client.admin.command("shutdown")
        except load.PyMongoError:
            pass  # A successful shutdown closes this connection.
        finally:
            client.close()
        for _ in range(20):
            try:
                with socket.create_connection(("127.0.0.1",55433),timeout=0.5):
                    time.sleep(0.5)
            except OSError:
                load.save_json(OUT / "server_shutdown.json",{"utc":datetime.now(timezone.utc).isoformat(),"isolated_port":55433,"port_closed":True})
                break
        else:
            raise RuntimeError("Test port still open after shutdown request")
        print("Isolated server stopped; test port 55433 is closed")
    elif mode.startswith("protect-"):
        hashes = protected_hashes()
        if mode == "protect-before":
            load.save_json(OUT / "protected_before.json", hashes)
        else:
            before = json.loads((OUT / "protected_before.json").read_text())
            assert before == hashes, "Protected source/SQL files changed"
            load.save_json(OUT / "protected_after.json", {"files":len(hashes), "all_hashes_unchanged":True, "sha256":hashes})
        print(mode, len(hashes), "files")
    else:
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(Offline if mode == "offline" else Isolated)
        result = unittest.TextTestRunner(verbosity=2, stream=sys.stdout).run(suite)
        load.save_json(OUT / (mode + "_tests.json"), {"tests":result.testsRun,"failures":len(result.failures),"errors":len(result.errors),"successful":result.wasSuccessful()})
        raise SystemExit(not result.wasSuccessful())
