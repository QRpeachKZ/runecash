use std::collections::HashMap;
use std::path::PathBuf;

use runecash_domain::*;
use serde_json::Value;

fn contracts_scenario_path(name: &str) -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("../../../contracts/scenarios")
        .join(name)
}

#[test]
fn domain_invariants_contract_fixtures() {
    let raw = std::fs::read_to_string(contracts_scenario_path("domain_invariants.json"))
        .expect("read domain_invariants.json");
    let doc: Value = serde_json::from_str(&raw).expect("parse domain_invariants.json");

    // Valid accounts
    for item in doc["accounts"]["valid"].as_array().unwrap() {
        let acc: Account = serde_json::from_value(item["entity"].clone()).unwrap();
        acc.validate()
            .unwrap_or_else(|e| panic!("expected valid account {}: {e}", item["case"]));
    }

    // Invalid accounts
    for item in doc["accounts"]["invalid"].as_array().unwrap() {
        let expected = item["expected_error_code"].as_str().unwrap();
        let acc: Account = serde_json::from_value(item["entity"].clone()).unwrap();
        let err = acc
            .validate()
            .expect_err(&format!("expected error for {}", item["case"]));
        assert_eq!(err.code, expected, "case {}", item["case"]);
    }

    // Valid categories + invalid mutations
    let mut tree: HashMap<String, Category> = HashMap::new();
    for val in doc["categories"]["valid_tree"].as_array().unwrap() {
        let cat: Category = serde_json::from_value(val.clone()).unwrap();
        cat.validate().unwrap();
        if let Some(ref pid) = cat.parent_id {
            let parent = tree.get(pid).expect("parent in valid_tree");
            cat.validate_against_parent(parent).unwrap();
        }
        tree.insert(cat.id.clone(), cat);
    }

    for item in doc["categories"]["invalid_mutations"].as_array().unwrap() {
        let case = item["case"].as_str().unwrap();
        let expected = item["expected_error_code"].as_str().unwrap();
        let cat: Category = serde_json::from_value(item["entity"].clone()).unwrap();
        let res = cat.validate().and_then(|()| {
            // Check reparenting root with active children
            if tree.contains_key(&cat.id)
                && cat.parent_id.is_some()
                && tree.values().any(|c| {
                    c.parent_id.as_deref() == Some(cat.id.as_str()) && c.deleted_at.is_none()
                })
            {
                return Err(DomainError::new(
                    "category_has_active_children",
                    "Root has active children",
                ));
            }
            if let Some(ref pid) = cat.parent_id
                && let Some(parent) = tree.get(pid)
            {
                cat.validate_against_parent(parent)?;
            }
            Ok(())
        });
        let err = res.expect_err(&format!("expected error for {case}"));
        assert_eq!(err.code, expected, "case {case}");
    }

    // Origin validation
    for valid_origin in doc["origin_validation"]["valid"].as_array().unwrap() {
        validate_origin(valid_origin.as_str().unwrap()).unwrap();
    }
    for invalid_origin in doc["origin_validation"]["invalid"].as_array().unwrap() {
        let err = validate_origin(invalid_origin.as_str().unwrap()).unwrap_err();
        assert_eq!(err.code, "invalid_origin");
    }

    // Invalid transactions (including JSON float amount_minor)
    for item in doc["transactions"]["invalid"].as_array().unwrap() {
        let case = item["case"].as_str().unwrap();
        let expected = item["expected_error_code"].as_str().unwrap();
        let err = parse_and_validate_transaction_json(&item["entity"])
            .expect_err(&format!("expected error for {case}"));
        assert_eq!(err.code, expected, "case {case}");
    }
}

#[test]
fn snapshot_v1_domain_validation_fixtures() {
    let raw = std::fs::read_to_string(contracts_scenario_path("snapshot_v1.json"))
        .expect("read snapshot_v1.json");
    let doc: Value = serde_json::from_str(&raw).expect("parse snapshot_v1.json");

    let snap = SnapshotV1::from_json_value(&doc["valid_roundtrip"]["snapshot"]).unwrap();
    snap.validate().unwrap();
    let json1 = snap.to_canonical_json_pretty().unwrap();
    let snap2 = SnapshotV1::from_json_str(&json1).unwrap();
    let json2 = snap2.to_canonical_json_pretty().unwrap();
    assert_eq!(
        json1, json2,
        "canonical snapshot serialization must be deterministic"
    );

    for item in doc["invalid_snapshots"].as_array().unwrap() {
        let case = item["case"].as_str().unwrap();
        let expected = item["expected_error_code"].as_str().unwrap();
        let res = SnapshotV1::from_json_value(&item["snapshot"]).and_then(|s| s.validate());
        let err = res.expect_err(&format!("expected invalid snapshot for {case}"));
        assert_eq!(err.code, expected, "case {case}");
    }
}

#[test]
fn sync_protocol_clock_skew_and_additive_dto_fixtures() {
    let raw = std::fs::read_to_string(contracts_scenario_path("sync_protocol.json"))
        .expect("read sync_protocol.json");
    let doc: Value = serde_json::from_str(&raw).expect("parse sync_protocol.json");

    let scenarios = doc["scenarios"].as_array().unwrap();
    let skew_scen = scenarios
        .iter()
        .find(|s| s["id"] == "clock_skew_warning_threshold")
        .unwrap();
    for case in skew_scen["cases"].as_array().unwrap() {
        let client = case["client_utc"].as_str().unwrap();
        let server = case["server_time"].as_str().unwrap();
        let expected_ms = case["expected_skew_ms"].as_u64().unwrap();
        let expected_warn = case["expected_warning"].as_bool().unwrap();
        let (skew_ms, warn) = evaluate_clock_skew_strs(client, server).unwrap();
        assert_eq!(skew_ms, expected_ms);
        assert_eq!(warn, expected_warn);
    }

    // Additive compatibility: unknown fields in sync responses MUST be ignored.
    let resp_json = r#"{
        "protocol_version": 1,
        "server_time": "2026-12-19T12:00:00.000Z",
        "extra_future_field": { "nested": true },
        "results": [{
            "entity_type": "account",
            "entity_id": "019b3500-0000-7000-8000-000000000001",
            "status": "applied",
            "server_seq": 1,
            "future_hint": "ignored"
        }]
    }"#;
    let parsed: SyncPushResponse = serde_json::from_str(resp_json).unwrap();
    assert_eq!(parsed.results.len(), 1);
    assert_eq!(parsed.results[0].status, SyncPushResultStatus::Applied);
}

#[test]
fn fixed_point_calculator_and_uuidv7_invariants() {
    assert_eq!(eval_calc_expression("125.50 + 74.50").unwrap(), 20_000);
    assert_eq!(eval_calc_expression("100 + 50 × 2").unwrap(), 20_000);
    assert_eq!(eval_calc_expression("100 / 3").unwrap(), 3_333);
    assert_eq!(eval_calc_expression("10,50 − 0,25").unwrap(), 1_025);
    assert_eq!(eval_calc_expression("320 +").unwrap(), 32_000);
    assert_eq!(
        eval_calc_expression("10 / 0").unwrap_err().code,
        "invalid_amount"
    );
    assert_eq!(format_minor(1_005_000, "RUB"), "10 050 ₽");
    assert_eq!(format_minor(49_750, "USD"), "497.50 $");
    assert_eq!(origin_badge_label("agent:hermes"), Some("hermes"));
    assert_eq!(origin_badge_label("mobile"), None);

    let id1 = new_uuidv7();
    let id2 = new_uuidv7();
    validate_uuidv7(&id1).unwrap();
    validate_uuidv7(&id2).unwrap();
    assert!(
        id2 > id1,
        "consecutive UUIDv7 values must be strictly monotonic"
    );
}
