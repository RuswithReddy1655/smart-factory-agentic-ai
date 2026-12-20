# Database Integrity Audit Report

- **Database:** `database/smart_factory.db` (`139,264` bytes, read-only audit)
- **Backup:** `database/smart_factory.db.bak_level2b` (`106,496` bytes, pre-Level-2B snapshot)

| Test ID | Component | Test Objective | Test Steps | Expected Result | Actual Result | Status | Evidence | Issues Identified | Recommended Fixes |
| :--- | :--- | :--- | :--- | :--- | :--- | :---: | :--- | :--- | :--- |
| `DB-01` | Physical Integrity | Check SQLite corruption | `PRAGMA integrity_check` (`mode=ro`) | `ok` | `ok` | **PASS** | Read-only SQLite probe | None | None |
| `DB-02` | Foreign Keys & Orphans | Check referential integrity across all 7 tables | `PRAGMA foreign_key_check` + explicit orphan queries | 0 FK violations, 0 orphans | `0` FK issues, `0` orphans across all chains | **PASS** | Read-only SQLite probe | None | None |
| `DB-03` | Schema & Row Inventory | Verify all 7 expected tables & counts | Inspect `sqlite_master` + `COUNT(*)` | Exact tables present with preserved data | `sensor_readings=12`, `anomaly_reports=12`, `risk_assessments=12`, `decisions=12`, `executions=12`, `audit_logs=16`, `ai_insights=1` | **PASS** | Read-only SQLite probe | Historical `machine_id="critical"` exists in 6 tables (F-08) | Preserved untouched per rules; filtered read-only in dashboard |
| `DB-04` | Idempotent Migration | Repeated `Database.initialize()` leaves data intact | Run `test_table_creation_and_idempotent_initialization` | No errors or data loss | Passed | **PASS** | `test_ai_insights.py` | None | None |
| `DB-05` | Deduplication & Nullable FKs | Prevent duplicate `insight_id` / `action_id`; support null FKs | Run `test_duplicate_request_handling_does_not_create_duplicates` & null-FK test | Single row per `action_id`; null FKs accepted | Passed | **PASS** | `test_ai_insights.py` | None | None |
| `DB-06` | Secret Redaction in DB | Confirm zero secrets persisted in any table | Regex scan for `nvapi-...` & `Bearer ...` across every cell in all 7 tables | `0` hits | **`0` hits** | **PASS** | Full DB scan | None | None |
| `DB-07` | Read-Only Dashboard Access | Confirm dashboard reads never mutate DB | Compare `mtime_ns` before/after `FactoryDataLoader.load_snapshot()` | Identical timestamp (`mode=ro`) | Identical `mtime_ns` | **PASS** | `test_ai_insights.py` | None | None |
| `DB-08` | Invalid Machine ID Hygiene | Audit distinct `machine_id` values | `SELECT DISTINCT machine_id` per table | Only valid machine IDs | `['CNC-MILL-01', 'critical']` (historical row) | **PARTIAL** *(legacy row)* | Read-only SQLite probe | 1 pre-fix row with `machine_id="critical"` | **Fixed for new requests (F-02)**; legacy row retained intentionally |
