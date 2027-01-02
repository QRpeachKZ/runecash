use std::env;
use std::fs;
use std::process;

use runecash_domain::{
    SnapshotV1, Transaction, TransactionStatus, TransactionType, new_uuidv7, now_utc_rfc3339_ms,
};
use runecash_store::{Store, seed_starter_if_empty};
use runecash_sync::{SyncClient, SyncClientConfig, update_sync_config_validated};

fn main() {
    if let Err(err) = run() {
        eprintln!("runecash-sync-cli error: {err}");
        process::exit(1);
    }
}

fn run() -> Result<(), Box<dyn std::error::Error>> {
    let args: Vec<String> = env::args().skip(1).collect();
    if args.is_empty() {
        print_usage();
        return Err("missing command".into());
    }

    let mut db_path: Option<String> = None;
    let mut rest: Vec<String> = Vec::new();
    let mut i = 0;
    while i < args.len() {
        if args[i] == "--db" {
            let val = args.get(i + 1).ok_or("missing value for --db")?;
            db_path = Some(val.clone());
            i += 2;
        } else {
            rest.push(args[i].clone());
            i += 1;
        }
    }

    let db = db_path.ok_or("--db <path> is required")?;
    let cmd = rest
        .first()
        .map(String::as_str)
        .ok_or("missing subcommand")?;
    let cmd_args = &rest[1..];

    let store = Store::open(&db)?;

    match cmd {
        "init-db" => {
            let out = serde_json::json!({
                "status": "ok",
                "db": db,
                "schema_version": store.schema_version()?,
                "journal_mode": store.journal_mode()?,
            });
            println!("{}", serde_json::to_string_pretty(&out)?);
        }
        "seed" => {
            let seeded = seed_starter_if_empty(&store)?;
            let out = serde_json::json!({ "status": "ok", "seeded": seeded });
            println!("{}", serde_json::to_string_pretty(&out)?);
        }
        "import-snapshot" => {
            let file = cmd_args.first().ok_or("import-snapshot requires <file>")?;
            let raw = fs::read_to_string(file)?;
            let snap = SnapshotV1::from_json_str(&raw)?;
            let stats = store.import_snapshot_v1(&snap)?;
            let out = serde_json::json!({
                "status": "ok",
                "applied": stats.applied,
                "noop": stats.noop,
                "superseded": stats.superseded,
            });
            println!("{}", serde_json::to_string_pretty(&out)?);
        }
        "export-snapshot" => {
            let file = cmd_args.first().ok_or("export-snapshot requires <file>")?;
            let snap = store.export_snapshot_v1(true)?;
            let json = snap.to_canonical_json_pretty()?;
            fs::write(file, json)?;
            let out = serde_json::json!({
                "status": "ok",
                "file": file,
                "accounts": snap.accounts.len(),
                "categories": snap.categories.len(),
                "transactions": snap.transactions.len(),
            });
            println!("{}", serde_json::to_string_pretty(&out)?);
        }
        "create-tx" => {
            let account_id = flag(cmd_args, "--account")?.ok_or("--account is required")?;
            let tx_type_s = flag(cmd_args, "--type")?.unwrap_or_else(|| "expense".to_string());
            let amount_s = flag(cmd_args, "--amount-minor")?.ok_or("--amount-minor is required")?;
            let amount_minor: i64 = amount_s.parse()?;
            let category_id = flag(cmd_args, "--category")?;
            let note = flag(cmd_args, "--note")?;
            let tags = flag(cmd_args, "--tags")?
                .map(|s| {
                    s.split(',')
                        .map(|t| t.trim().to_string())
                        .filter(|t| !t.is_empty())
                        .collect()
                })
                .unwrap_or_default();
            let status_s = flag(cmd_args, "--status")?.unwrap_or_else(|| "confirmed".to_string());
            let origin = flag(cmd_args, "--origin")?.unwrap_or_else(|| "mobile".to_string());
            let now = now_utc_rfc3339_ms();
            let occurred_at = flag(cmd_args, "--occurred-at")?.unwrap_or_else(|| now.clone());
            let updated_at = flag(cmd_args, "--updated-at")?.unwrap_or_else(|| now.clone());
            let id = flag(cmd_args, "--id")?.unwrap_or_else(new_uuidv7);

            let tx = Transaction {
                id,
                account_id,
                category_id,
                tx_type: TransactionType::parse(&tx_type_s)?,
                amount_minor,
                occurred_at,
                note,
                tags,
                transfer_group_id: None,
                status: TransactionStatus::parse(&status_s)?,
                origin,
                updated_at,
                deleted_at: None,
            };
            store.upsert_transaction(&tx)?;
            println!("{}", serde_json::to_string_pretty(&tx)?);
        }
        "create-transfer" => {
            let from_account =
                flag(cmd_args, "--from-account")?.ok_or("--from-account is required")?;
            let to_account = flag(cmd_args, "--to-account")?.ok_or("--to-account is required")?;
            let from_amount_minor: i64 = flag(cmd_args, "--from-amount-minor")?
                .ok_or("--from-amount-minor is required")?
                .parse()?;
            let to_amount_minor: i64 = match flag(cmd_args, "--to-amount-minor")? {
                Some(v) => v.parse()?,
                None => from_amount_minor,
            };
            let note = flag(cmd_args, "--note")?;
            let tags: Vec<String> = flag(cmd_args, "--tags")?
                .map(|s| {
                    s.split(',')
                        .map(|t| t.trim().to_string())
                        .filter(|t| !t.is_empty())
                        .collect()
                })
                .unwrap_or_default();
            let status_s = flag(cmd_args, "--status")?.unwrap_or_else(|| "confirmed".to_string());
            let status = TransactionStatus::parse(&status_s)?;
            let origin = flag(cmd_args, "--origin")?.unwrap_or_else(|| "mobile".to_string());
            let now = now_utc_rfc3339_ms();
            let occurred_at = flag(cmd_args, "--occurred-at")?.unwrap_or_else(|| now.clone());
            let updated_at = flag(cmd_args, "--updated-at")?.unwrap_or_else(|| now.clone());
            let group_id = flag(cmd_args, "--group-id")?.unwrap_or_else(new_uuidv7);
            let out_id = flag(cmd_args, "--out-id")?.unwrap_or_else(new_uuidv7);
            let in_id = flag(cmd_args, "--in-id")?.unwrap_or_else(new_uuidv7);

            let out_leg = Transaction {
                id: out_id,
                account_id: from_account,
                category_id: None,
                tx_type: TransactionType::TransferOut,
                amount_minor: from_amount_minor,
                occurred_at: occurred_at.clone(),
                note: note.clone(),
                tags: tags.clone(),
                transfer_group_id: Some(group_id.clone()),
                status,
                origin: origin.clone(),
                updated_at: updated_at.clone(),
                deleted_at: None,
            };
            let in_leg = Transaction {
                id: in_id,
                account_id: to_account,
                category_id: None,
                tx_type: TransactionType::TransferIn,
                amount_minor: to_amount_minor,
                occurred_at,
                note,
                tags,
                transfer_group_id: Some(group_id.clone()),
                status,
                origin,
                updated_at,
                deleted_at: None,
            };
            store.create_transfer(&out_leg, &in_leg)?;
            let out = serde_json::json!({
                "transfer_group_id": group_id,
                "transfer_out": out_leg,
                "transfer_in": in_leg,
            });
            println!("{}", serde_json::to_string_pretty(&out)?);
        }
        "update-tx" => {
            let id = flag(cmd_args, "--id")?.ok_or("--id is required")?;
            let mut tx = store
                .get_transaction(&id)?
                .ok_or_else(|| format!("Transaction '{id}' not found"))?;
            if let Some(amt) = flag(cmd_args, "--amount-minor")? {
                tx.amount_minor = amt.parse()?;
            }
            if let Some(note) = flag(cmd_args, "--note")? {
                tx.note = Some(note);
            }
            if let Some(cat) = flag(cmd_args, "--category")? {
                tx.category_id = if cat.is_empty() { None } else { Some(cat) };
            }
            if let Some(status_s) = flag(cmd_args, "--status")? {
                tx.status = TransactionStatus::parse(&status_s)?;
            }
            if let Some(origin) = flag(cmd_args, "--origin")? {
                tx.origin = origin;
            }
            tx.updated_at = flag(cmd_args, "--updated-at")?.unwrap_or_else(now_utc_rfc3339_ms);
            store.upsert_transaction(&tx)?;
            println!("{}", serde_json::to_string_pretty(&tx)?);
        }
        "sync-now" => {
            let url = flag(cmd_args, "--url")?;
            let token = flag(cmd_args, "--token")?;
            let device_id = flag(cmd_args, "--device-id")?;
            let bootstrap = cmd_args.iter().any(|a| a == "--bootstrap");
            if url.is_some() || token.is_some() || device_id.is_some() {
                let current = store.get_sync_state()?;
                // Validates --url BEFORE persisting: a rejected address must never
                // replace a working server URL in sync_state.
                update_sync_config_validated(
                    &store,
                    url.as_deref().or(current.server_url.as_deref()),
                    token.as_deref().or(current.auth_token.as_deref()),
                    device_id.as_deref(),
                )?;
            }
            let cfg = SyncClientConfig::from_store(&store)?;
            let client = SyncClient::new(cfg)?;
            let report = client.sync_now(&store, bootstrap)?;
            println!("{}", serde_json::to_string_pretty(&report)?);
        }
        "balances" => {
            let balances = store.account_balances(true)?;
            println!("{}", serde_json::to_string_pretty(&balances)?);
        }
        "reports" => {
            let from = flag(cmd_args, "--from")?;
            let to = flag(cmd_args, "--to")?;
            let account = flag(cmd_args, "--account")?;
            let report = store.period_report(from.as_deref(), to.as_deref(), account.as_deref())?;
            println!("{}", serde_json::to_string_pretty(&report)?);
        }
        other => {
            print_usage();
            return Err(format!("unknown subcommand '{other}'").into());
        }
    }

    Ok(())
}

fn flag(args: &[String], name: &str) -> Result<Option<String>, String> {
    for (idx, arg) in args.iter().enumerate() {
        if arg == name {
            let val = args
                .get(idx + 1)
                .ok_or_else(|| format!("missing value for {name}"))?;
            return Ok(Some(val.clone()));
        }
    }
    Ok(None)
}

fn print_usage() {
    eprintln!(
        "Usage: runecash-sync-cli --db <path> <init-db|seed|import-snapshot|export-snapshot|create-tx|create-transfer|update-tx|sync-now|balances|reports> [args]"
    );
}
