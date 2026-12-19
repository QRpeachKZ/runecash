use std::io::{BufRead, BufReader, Read, Write};
use std::net::TcpListener;
use std::thread;
use std::time::Duration;

use runecash_domain::*;
use runecash_store::Store;
use runecash_sync::{SyncClient, SyncClientConfig};
use serde_json::json;

fn spawn_mock_server(responses: Vec<(u16, String)>) -> (String, thread::JoinHandle<Vec<String>>) {
    let listener = TcpListener::bind("127.0.0.1:0").expect("bind mock server");
    let addr = listener.local_addr().unwrap();
    let handle = thread::spawn(move || {
        let mut received_requests = Vec::new();
        for (status, body) in responses {
            let (mut stream, _) = listener.accept().expect("accept");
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
            received_requests.push(format!(
                "{}|{}",
                req_line.trim(),
                String::from_utf8_lossy(&req_body)
            ));
            let resp = format!(
                "HTTP/1.1 {status} OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
                body.len(),
                body
            );
            stream.write_all(resp.as_bytes()).unwrap();
            stream.flush().unwrap();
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
