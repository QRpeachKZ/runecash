use std::io::{BufRead, BufReader, Read, Write};
use std::net::TcpListener;
use std::thread;
use std::time::Duration;

use runecash_domain::*;
use runecash_store::Store;
use runecash_sync::{SyncClient, SyncClientConfig, update_sync_config_validated};
use serde_json::json;

fn read_request(stream: &std::net::TcpStream) -> String {
    let mut reader = BufReader::new(stream.try_clone().unwrap());
    let mut req_line = String::new();
    reader.read_line(&mut req_line).unwrap();
    let mut content_len = 0usize;
    loop {
        let mut line = String::new();
        reader.read_line(&mut line).unwrap();
        let lower = line.to_ascii_lowercase();
        if let Some(v) = lower.strip_prefix("content-length:") {
            content_len = v.trim().parse().unwrap_or(0);
        }
        if line == "\r\n" || line.is_empty() {
            break;
        }
    }
    let mut req_body = vec![0u8; content_len];
    if content_len > 0 {
        reader.read_exact(&mut req_body).unwrap();
    }
    format!("{}|{}", req_line.trim(), String::from_utf8_lossy(&req_body))
}

fn write_response(stream: &mut std::net::TcpStream, status: u16, body: &str) {
    let resp = format!(
        "HTTP/1.1 {status} OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
        body.len(),
        body
    );
    stream.write_all(resp.as_bytes()).unwrap();
    stream.flush().unwrap();
}

fn spawn_mock_server(responses: Vec<(u16, String)>) -> (String, thread::JoinHandle<Vec<String>>) {
    let listener = TcpListener::bind("127.0.0.1:0").expect("bind mock server");
    let addr = listener.local_addr().unwrap();
    let handle = thread::spawn(move || {
        let mut received_requests = Vec::new();
        for (status, body) in responses {
            let (mut stream, _) = listener.accept().expect("accept");
            received_requests.push(read_request(&stream));
            write_response(&mut stream, status, &body);
        }
        received_requests
    });
    (format!("http://{addr}"), handle)
}

#[test]
fn sync_client_push_pull_clock_skew_and_rejected_items() {
    let store = Store::open_in_memory().unwrap();
    let acc_id = "019b3500-0000-7000-8000-000000003001".to_string();
    let acc = Account {
        id: acc_id.clone(),
        name: "Cards RUB".to_string(),
        currency: "RUB".to_string(),
        opening_balance_minor: 100_000,
        opening_balance_at: "2026-12-01T00:00:00.000Z".to_string(),
        archived_at: None,
        updated_at: "2026-12-19T08:00:00.000Z".to_string(),
        deleted_at: None,
    };
    store.upsert_account(&acc).unwrap();

    // Server returns far-skewed server_time (120s in future -> warning = true) + unknown additive fields,
    // and pull returns an agent:hermes transaction.
    let skewed_server_time = format_utc_ms(now_utc_ms() + 120_000);
    let push_body = json!({
        "protocol_version": 1,
        "server_time": skewed_server_time,
        "future_server_flag": true,
        "results": [
            {
                "entity_type": "account",
                "entity_id": acc_id,
                "status": "applied",
                "server_seq": 1,
                "reason_code": null,
                "message": null
            }
        ]
    })
    .to_string();

    let agent_tx_id = "019b3500-0000-7000-8000-000000003002";
    let pull_body = json!({
        "protocol_version": 1,
        "server_time": skewed_server_time,
        "since_seq": 0,
        "next_seq": 2,
        "has_more": false,
        "extra_pull_meta": "ignored",
        "changes": [
            {
                "server_seq": 2,
                "entity_type": "transaction",
                "entity": {
                    "id": agent_tx_id,
                    "account_id": acc_id,
                    "category_id": null,
                    "type": "expense",
                    "amount_minor": 32000,
                    "occurred_at": "2026-12-19T09:00:00.000Z",
                    "note": "Coffee logged by Hermes",
                    "tags": ["coffee"],
                    "transfer_group_id": null,
                    "status": "confirmed",
                    "origin": "agent:hermes",
                    "updated_at": "2026-12-19T09:00:00.000Z",
                    "deleted_at": null
                }
            }
        ]
    })
    .to_string();

    let (base_url, handle) = spawn_mock_server(vec![(200, push_body), (200, pull_body)]);
    store
        .update_sync_config(
            Some(&base_url),
            Some("test-mobile-token"),
            Some("pixel-9-test"),
        )
        .unwrap();

    let client = SyncClient::new(SyncClientConfig {
        server_url: base_url,
        auth_token: "test-mobile-token".to_string(),
        device_id: "pixel-9-test".to_string(),
        timeout: Duration::from_secs(5),
    })
    .unwrap();

    let report = client.sync_now(&store, false).unwrap();
    let reqs = handle.join().unwrap();
    assert_eq!(reqs.len(), 2);
    assert!(reqs[0].starts_with("POST /api/v1/sync/push"));
    assert!(reqs[1].starts_with("GET /api/v1/sync/pull?since_seq=0&limit=500"));

    assert_eq!(report.push.applied, 1);
    assert_eq!(report.pull.applied, 1);
    assert_eq!(report.pull.next_seq, 2);
    assert!(report.clock_skew_warning, "120s skew must trigger warning");

    assert_eq!(store.outbox_count().unwrap(), 0);
    let state = store.get_sync_state().unwrap();
    assert_eq!(state.last_synced_seq, 2);
    assert!(state.clock_skew_warning);

    let pulled = store
        .get_transaction(agent_tx_id)
        .unwrap()
        .expect("agent tx persisted");
    assert_eq!(pulled.origin, "agent:hermes");
    assert_eq!(pulled.amount_minor, 32000);
}

fn test_config(server_url: &str) -> SyncClientConfig {
    SyncClientConfig {
        server_url: server_url.to_string(),
        auth_token: "test-mobile-token".to_string(),
        device_id: "pixel-9-test".to_string(),
        timeout: Duration::from_secs(5),
    }
}

#[test]
fn sync_client_rejects_cleartext_http_outside_loopback() {
    for url in [
        "http://runecash.example.com",
        "http://192.168.1.20:8080",
        "http://172.16.0.2",
    ] {
        let err = match SyncClient::new(test_config(url)) {
            Err(err) => err,
            Ok(_) => panic!("{url} must not be accepted"),
        };
        assert!(
            err.to_string().contains("must use https"),
            "unexpected error for {url}: {err}"
        );
    }
}

#[test]
fn sync_client_rejects_missing_or_non_http_scheme() {
    for url in ["runecash.example.com", "ftp://runecash.example.com"] {
        assert!(
            SyncClient::new(test_config(url)).is_err(),
            "{url} must not be accepted"
        );
    }
}

#[test]
fn sync_client_accepts_https_and_loopback_http() {
    for url in [
        "https://runecash.example.com",
        "http://127.0.0.1:8080",
        "http://localhost:8080",
        "http://[::1]:8080",
    ] {
        assert!(
            SyncClient::new(test_config(url)).is_ok(),
            "{url} must be accepted"
        );
    }
}

fn account_json(id: &str, name: &str, opening: i64, updated_at: &str) -> serde_json::Value {
    json!({
        "id": id,
        "name": name,
        "currency": "RUB",
        "opening_balance_minor": opening,
        "opening_balance_at": "2026-12-01T00:00:00.000Z",
        "archived_at": null,
        "updated_at": updated_at,
        "deleted_at": null
    })
}

fn transaction_json(
    id: &str,
    account_id: &str,
    amount: i64,
    updated_at: &str,
) -> serde_json::Value {
    json!({
        "id": id,
        "account_id": account_id,
        "category_id": null,
        "type": "expense",
        "amount_minor": amount,
        "occurred_at": "2026-12-19T09:00:00.000Z",
        "note": null,
        "tags": [],
        "transfer_group_id": null,
        "status": "confirmed",
        "origin": "mobile",
        "updated_at": updated_at,
        "deleted_at": null
    })
}

#[test]
fn sync_pull_buffers_pages_so_cross_page_foreign_keys_apply() {
    let store = Store::open_in_memory().unwrap();
    let acc_id = "019b3500-0000-7000-8000-000000003101".to_string();
    let tx_id = "019b3500-0000-7000-8000-000000003102".to_string();
    let server_time = now_utc_rfc3339_ms();

    // Page 1 holds a transaction whose account only arrives on page 2 (the account was
    // updated later, so its server_seq is higher). Applying page 1 alone would violate
    // the foreign key and pin the cursor forever.
    let page1 = json!({
        "protocol_version": 1,
        "server_time": server_time,
        "since_seq": 0,
        "next_seq": 1,
        "has_more": true,
        "changes": [
            {"server_seq": 1, "entity_type": "transaction", "entity": transaction_json(&tx_id, &acc_id, 32000, "2026-12-19T09:00:00.000Z")}
        ]
    })
    .to_string();
    let page2 = json!({
        "protocol_version": 1,
        "server_time": server_time,
        "since_seq": 1,
        "next_seq": 2,
        "has_more": false,
        "changes": [
            {"server_seq": 2, "entity_type": "account", "entity": account_json(&acc_id, "Server Acc", 1000, "2026-12-19T12:00:00.000Z")}
        ]
    })
    .to_string();

    let (base_url, handle) = spawn_mock_server(vec![(200, page1), (200, page2)]);
    let client = SyncClient::new(test_config(&base_url)).unwrap();
    let summary = client.pull_changes(&store).unwrap();
    let reqs = handle.join().unwrap();

    assert_eq!(reqs.len(), 2);
    assert!(reqs[0].starts_with("GET /api/v1/sync/pull?since_seq=0&limit=500"));
    assert!(reqs[1].starts_with("GET /api/v1/sync/pull?since_seq=1&limit=500"));
    assert_eq!(summary.applied, 2);
    assert_eq!(summary.next_seq, 2);
    assert!(store.get_account(&acc_id).unwrap().is_some());
    assert!(store.get_transaction(&tx_id).unwrap().is_some());
    assert_eq!(store.get_sync_state().unwrap().last_synced_seq, 2);
}

#[test]
fn sync_superseded_push_repairs_local_row_behind_cursor() {
    let store = Store::open_in_memory().unwrap();
    let acc_id = "019b3500-0000-7000-8000-000000003201".to_string();
    let server_time = now_utc_rfc3339_ms();

    let push_body = json!({
        "protocol_version": 1,
        "server_time": server_time,
        "results": [
            {"entity_type": "account", "entity_id": acc_id, "status": "superseded", "server_seq": 5, "reason_code": "server_newer", "message": null}
        ]
    })
    .to_string();
    // The winning row lives at seq 5, ALREADY below the stored cursor: a plain pull
    // (server_seq > 5) would never deliver it.
    let pull_body = json!({
        "protocol_version": 1,
        "server_time": server_time,
        "since_seq": 4,
        "next_seq": 5,
        "has_more": false,
        "changes": [
            {"server_seq": 5, "entity_type": "account", "entity": account_json(&acc_id, "Server winner", 9999, "2026-12-19T12:00:00.000Z")}
        ]
    })
    .to_string();

    let (base_url, handle) = spawn_mock_server(vec![(200, push_body), (200, pull_body)]);
    store
        .update_sync_config(
            Some(&base_url),
            Some("test-mobile-token"),
            Some("pixel-9-test"),
        )
        .unwrap();
    store.apply_pulled_changes(&[], 5).unwrap();
    // Local edit with an OLDER timestamp (clock skew), queued for push.
    let local = Account {
        id: acc_id.clone(),
        name: "Local edit".to_string(),
        currency: "RUB".to_string(),
        opening_balance_minor: 1000,
        opening_balance_at: "2026-12-01T00:00:00.000Z".to_string(),
        archived_at: None,
        updated_at: "2026-12-19T10:00:00.000Z".to_string(),
        deleted_at: None,
    };
    store.upsert_account(&local).unwrap();

    let client = SyncClient::new(test_config(&base_url)).unwrap();
    let report = client.sync_now(&store, false).unwrap();
    let reqs = handle.join().unwrap();

    assert_eq!(reqs.len(), 2);
    assert!(reqs[0].starts_with("POST /api/v1/sync/push"));
    assert!(
        reqs[1].starts_with("GET /api/v1/sync/pull?since_seq=4&limit=500"),
        "repair pull must restart one sequence before the winner: {}",
        reqs[1]
    );
    assert_eq!(report.push.superseded, 1);
    assert_eq!(report.push.min_superseded_seq, Some(5));
    let acc = store.get_account(&acc_id).unwrap().unwrap();
    assert_eq!(acc.name, "Server winner");
    assert_eq!(acc.opening_balance_minor, 9999);
    assert_eq!(store.outbox_count().unwrap(), 0);
    assert_eq!(store.get_sync_state().unwrap().last_synced_seq, 5);
}

#[test]
fn sync_superseded_push_preserves_newer_inflight_edit() {
    let db_path = std::env::temp_dir().join(format!("runecash-inflight-{}.db", new_uuidv7()));
    let store = Store::open(&db_path).unwrap();
    let acc_id = "019b3500-0000-7000-8000-000000003301".to_string();
    store.apply_pulled_changes(&[], 5).unwrap();
    let v1 = Account {
        id: acc_id.clone(),
        name: "V1".to_string(),
        currency: "RUB".to_string(),
        opening_balance_minor: 1000,
        opening_balance_at: "2026-12-01T00:00:00.000Z".to_string(),
        archived_at: None,
        updated_at: "2026-12-19T10:00:00.000Z".to_string(),
        deleted_at: None,
    };
    store.upsert_account(&v1).unwrap();

    let server_time = now_utc_rfc3339_ms();
    let push_body = json!({
        "protocol_version": 1,
        "server_time": server_time,
        "results": [
            {"entity_type": "account", "entity_id": acc_id, "status": "superseded", "server_seq": 5, "reason_code": "server_newer", "message": null}
        ]
    })
    .to_string();
    let pull_body = json!({
        "protocol_version": 1,
        "server_time": server_time,
        "since_seq": 5,
        "next_seq": 5,
        "has_more": false,
        "changes": [
            {"server_seq": 5, "entity_type": "account", "entity": account_json(&acc_id, "Server winner", 9999, "2026-12-19T12:00:00.000Z")}
        ]
    })
    .to_string();

    // While the PUSH request is in flight, a second connection edits the same row with a
    // NEWER timestamp (local_rev increments). The superseded ack for the old rev must not
    // remove the outbox row, must not trigger a repair pull, and Pull LWW must keep the
    // newer local edit.
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let base_url = format!("http://{}", listener.local_addr().unwrap());
    let db_for_server = db_path.clone();
    let v1_for_server = v1.clone();
    let handle = thread::spawn(move || {
        let mut reqs = Vec::new();
        let (mut stream, _) = listener.accept().unwrap();
        reqs.push(read_request(&stream));
        let other = Store::open(&db_for_server).unwrap();
        let mut v2 = v1_for_server;
        v2.name = "Inflight edit".to_string();
        v2.opening_balance_minor = 7777;
        v2.updated_at = "2026-12-19T13:00:00.000Z".to_string();
        other.upsert_account(&v2).unwrap();
        drop(other);
        write_response(&mut stream, 200, &push_body);

        let (mut stream, _) = listener.accept().unwrap();
        reqs.push(read_request(&stream));
        write_response(&mut stream, 200, &pull_body);
        reqs
    });

    let client = SyncClient::new(test_config(&base_url)).unwrap();
    let report = client.sync_now(&store, false).unwrap();
    let reqs = handle.join().unwrap();

    assert_eq!(reqs.len(), 2);
    assert!(
        reqs[1].starts_with("GET /api/v1/sync/pull?since_seq=5&limit=500"),
        "no repair pull when the outbox row survived the ack: {}",
        reqs[1]
    );
    assert_eq!(report.push.min_superseded_seq, None);
    assert_eq!(report.pull.kept_local_dirty, 1);
    let acc = store.get_account(&acc_id).unwrap().unwrap();
    assert_eq!(acc.name, "Inflight edit");
    assert_eq!(acc.opening_balance_minor, 7777);
    assert!(
        store
            .outbox_local_rev(SyncEntityType::Account, &acc_id)
            .unwrap()
            .is_some(),
        "newer edit stays queued for the next push"
    );

    drop(store);
    let _ = std::fs::remove_file(&db_path);
    let _ = std::fs::remove_file(format!("{}-wal", db_path.display()));
    let _ = std::fs::remove_file(format!("{}-shm", db_path.display()));
}

#[test]
fn sync_config_rejects_invalid_url_without_persisting() {
    let store = Store::open_in_memory().unwrap();
    store
        .update_sync_config(
            Some("https://good.example.com"),
            Some("tok"),
            Some("pixel-9-test"),
        )
        .unwrap();

    let err =
        update_sync_config_validated(&store, Some("http://192.168.1.20:8080"), Some("tok"), None)
            .unwrap_err();
    assert!(err.to_string().contains("must use https"));
    let st = store.get_sync_state().unwrap();
    assert_eq!(st.server_url.as_deref(), Some("https://good.example.com"));
    assert_eq!(st.auth_token.as_deref(), Some("tok"));
}

#[test]
fn sync_delayed_response_from_old_server_does_not_overwrite_new_server_cursor() {
    let db_path = std::env::temp_dir().join(format!("runecash-server-switch-{}.db", new_uuidv7()));
    let store = Store::open(&db_path).unwrap();
    let server_time = now_utc_rfc3339_ms();

    let acc_from_a = "019b3500-0000-7000-8000-000000003401".to_string();
    let acc_from_b = "019b3500-0000-7000-8000-000000003402".to_string();

    // Server B has an account at seq 17 (lower than Server A's delayed seq 900).
    let pull_b_body = json!({
        "protocol_version": 1,
        "server_time": server_time,
        "since_seq": 0,
        "next_seq": 17,
        "has_more": false,
        "changes": [
            {"server_seq": 17, "entity_type": "account", "entity": account_json(&acc_from_b, "Server B Acc", 5000, "2026-12-19T12:00:00.000Z")}
        ]
    })
    .to_string();
    let (url_b, handle_b) = spawn_mock_server(vec![(200, pull_b_body)]);

    // Server A responds to pull with seq 900 AFTER another connection switches sync_state to Server B.
    let pull_a_body = json!({
        "protocol_version": 1,
        "server_time": server_time,
        "since_seq": 10,
        "next_seq": 900,
        "has_more": false,
        "changes": [
            {"server_seq": 900, "entity_type": "account", "entity": account_json(&acc_from_a, "Server A Acc", 9000, "2026-12-19T12:00:00.000Z")}
        ]
    })
    .to_string();
    let listener_a = TcpListener::bind("127.0.0.1:0").unwrap();
    let url_a = format!("http://{}", listener_a.local_addr().unwrap());

    store
        .update_sync_config(Some(&url_a), Some("token-a"), Some("pixel-9-test"))
        .unwrap();
    store.apply_pulled_changes(&[], 10).unwrap();

    let db_for_switch = db_path.clone();
    let url_b_for_switch = url_b.clone();
    let handle_a = thread::spawn(move || {
        let (mut stream, _) = listener_a.accept().unwrap();
        let req = read_request(&stream);
        // Simulate the user saving Server B's URL while Server A's pull is in flight.
        let other = Store::open(&db_for_switch).unwrap();
        other
            .update_sync_config(Some(&url_b_for_switch), Some("token-b"), None)
            .unwrap();
        drop(other);
        write_response(&mut stream, 200, &pull_a_body);
        req
    });

    let client_a = SyncClient::new(test_config(&url_a)).unwrap();
    let err = client_a.sync_now(&store, false).unwrap_err();
    assert!(
        matches!(
            err,
            runecash_sync::SyncError::Store(runecash_store::StoreError::SyncConfigChanged)
        ),
        "expected SyncConfigChanged when server URL switched mid-flight, got: {err}"
    );
    let req_a = handle_a.join().unwrap();
    assert!(req_a.starts_with("GET /api/v1/sync/pull?since_seq=10&limit=500"));

    // Server A's delayed response must NOT have advanced Server B's cursor, applied A's data,
    // or stamped an error onto Server B's sync_state.
    let st_after_a = store.get_sync_state().unwrap();
    assert_eq!(st_after_a.server_url.as_deref(), Some(url_b.as_str()));
    assert_eq!(st_after_a.last_synced_seq, 0);
    assert_eq!(st_after_a.last_sync_error, None);
    assert!(store.get_account(&acc_from_a).unwrap().is_none());

    // Now syncing with Server B starts from since_seq=0 and retrieves seq 17 cleanly.
    let client_b = SyncClient::new(SyncClientConfig::from_store(&store).unwrap()).unwrap();
    let rep_b = client_b.sync_now(&store, false).unwrap();
    let reqs_b = handle_b.join().unwrap();
    assert_eq!(reqs_b.len(), 1);
    assert!(
        reqs_b[0].starts_with("GET /api/v1/sync/pull?since_seq=0&limit=500"),
        "first pull against Server B must start at 0: {}",
        reqs_b[0]
    );
    assert_eq!(rep_b.pull.next_seq, 17);
    assert!(store.get_account(&acc_from_b).unwrap().is_some());
    assert_eq!(store.get_sync_state().unwrap().last_synced_seq, 17);

    drop(store);
    let _ = std::fs::remove_file(&db_path);
    let _ = std::fs::remove_file(format!("{}-wal", db_path.display()));
    let _ = std::fs::remove_file(format!("{}-shm", db_path.display()));
}

#[test]
fn sync_persisted_repair_pull_survives_pull_failure_between_cycles() {
    let store = Store::open_in_memory().unwrap();
    let acc_id = "019b3500-0000-7000-8000-000000003501".to_string();
    let server_time = now_utc_rfc3339_ms();

    let push_superseded = json!({
        "protocol_version": 1,
        "server_time": server_time,
        "results": [
            {"entity_type": "account", "entity_id": acc_id, "status": "superseded", "server_seq": 5, "reason_code": "server_newer", "message": null}
        ]
    })
    .to_string();
    let pull_fail = json!({
        "error": {"code": "temporary_unavailable", "message": "try again"}
    })
    .to_string();
    let pull_recover = json!({
        "protocol_version": 1,
        "server_time": server_time,
        "since_seq": 4,
        "next_seq": 5,
        "has_more": false,
        "changes": [
            {"server_seq": 5, "entity_type": "account", "entity": account_json(&acc_id, "Server winner", 8888, "2026-12-19T12:00:00.000Z")}
        ]
    })
    .to_string();

    let (base_url, handle) = spawn_mock_server(vec![
        (200, push_superseded),
        (503, pull_fail),
        (200, pull_recover),
    ]);
    store
        .update_sync_config(
            Some(&base_url),
            Some("test-mobile-token"),
            Some("pixel-9-test"),
        )
        .unwrap();
    store.apply_pulled_changes(&[], 5).unwrap();

    let stale_local = Account {
        id: acc_id.clone(),
        name: "Stale local".to_string(),
        currency: "RUB".to_string(),
        opening_balance_minor: 1000,
        opening_balance_at: "2026-12-01T00:00:00.000Z".to_string(),
        archived_at: None,
        updated_at: "2026-12-19T10:00:00.000Z".to_string(),
        deleted_at: None,
    };
    store.upsert_account(&stale_local).unwrap();

    let client = SyncClient::new(test_config(&base_url)).unwrap();
    // Cycle 1: Push succeeds (superseded at seq 5), Pull fails with 503.
    assert!(client.sync_now(&store, false).is_err());
    assert_eq!(store.outbox_count().unwrap(), 0);
    assert_eq!(
        store.get_sync_state().unwrap().repair_pull_from_seq,
        Some(4),
        "repair_pull_from_seq must remain persisted in SQLite after Pull failure"
    );
    assert_eq!(
        store.get_account(&acc_id).unwrap().unwrap().name,
        "Stale local"
    );

    // Cycle 2: outbox is empty, yet Pull resumes from persisted repair_pull_from_seq=4,
    // converges the local row to "Server winner", and atomically clears repair_pull_from_seq.
    let rep2 = client.sync_now(&store, false).unwrap();
    let reqs = handle.join().unwrap();
    assert_eq!(reqs.len(), 3);
    assert!(reqs[0].starts_with("POST /api/v1/sync/push"));
    assert!(reqs[1].starts_with("GET /api/v1/sync/pull?since_seq=4&limit=500"));
    assert!(reqs[2].starts_with("GET /api/v1/sync/pull?since_seq=4&limit=500"));
    assert_eq!(rep2.push.batches, 0);
    assert_eq!(rep2.pull.applied, 1);
    let acc = store.get_account(&acc_id).unwrap().unwrap();
    assert_eq!(acc.name, "Server winner");
    assert_eq!(acc.opening_balance_minor, 8888);
    let st = store.get_sync_state().unwrap();
    assert_eq!(st.repair_pull_from_seq, None);
    assert_eq!(st.last_synced_seq, 5);
}
