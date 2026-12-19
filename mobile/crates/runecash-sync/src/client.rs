use std::collections::HashMap;
use std::fmt;
use std::time::Duration;

use runecash_domain::{
    DomainError, HealthResponse, SyncEntityPayload, SyncEntityType, SyncErrorEnvelope,
    SyncPullChange, SyncPullResponse, SyncPushRequest, SyncPushResponse, SyncPushResultStatus,
    evaluate_clock_skew, now_utc_ms, now_utc_rfc3339_ms, validate_device_id,
};
use runecash_store::{Store, StoreError, SyncCycleToken};
use serde::{Deserialize, Serialize};
use url::{Host, Url};

pub const SYNC_PROTOCOL_VERSION: u32 = 1;
pub const MAX_BATCH_ITEMS: usize = 500;

#[derive(Debug)]
pub enum SyncError {
    NotConfigured,
    InvalidConfig(String),
    HttpStatus {
        status: u16,
        code: Option<String>,
        message: String,
    },
    Transport(String),
    Parse(String),
    Store(StoreError),
    Domain(DomainError),
}

impl fmt::Display for SyncError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::NotConfigured => write!(f, "Sync server URL or auth token is not configured"),
            Self::InvalidConfig(m) => write!(f, "Invalid sync config: {m}"),
            Self::HttpStatus {
                status,
                code,
                message,
            } => match code {
                Some(c) => write!(f, "HTTP {status} [{c}]: {message}"),
                None => write!(f, "HTTP {status}: {message}"),
            },
            Self::Transport(m) => write!(f, "Network error: {m}"),
            Self::Parse(m) => write!(f, "Response parse error: {m}"),
            Self::Store(e) => write!(f, "Store error: {e}"),
            Self::Domain(e) => write!(f, "Domain error: {e}"),
        }
    }
}

impl std::error::Error for SyncError {}

impl From<StoreError> for SyncError {
    fn from(value: StoreError) -> Self {
        Self::Store(value)
    }
}

impl From<DomainError> for SyncError {
    fn from(value: DomainError) -> Self {
        Self::Domain(value)
    }
}

#[derive(Debug, Clone)]
pub struct SyncClientConfig {
    pub server_url: String,
    pub auth_token: String,
    pub device_id: String,
    pub timeout: Duration,
}

impl SyncClientConfig {
    pub fn from_store(store: &Store) -> Result<Self, SyncError> {
        let state = store.get_sync_state()?;
        let server_url = state
            .server_url
            .filter(|u| !u.trim().is_empty())
            .ok_or(SyncError::NotConfigured)?;
        let auth_token = state
            .auth_token
            .filter(|t| !t.trim().is_empty())
            .ok_or(SyncError::NotConfigured)?;
        validate_device_id(&state.device_id)?;
        Ok(Self {
            server_url: server_url.trim_end_matches('/').to_string(),
            auth_token,
            device_id: state.device_id,
            timeout: Duration::from_secs(20),
        })
    }
}

#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct PushSummary {
    pub batches: usize,
    pub applied: usize,
    pub noop: usize,
    pub superseded: usize,
    pub rejected: usize,
    pub last_server_time: Option<String>,
    /// Lowest `server_seq` among `superseded` results whose outbox row was actually
    /// removed (no newer in-flight local edit). The next pull restarts from
    /// `min_superseded_seq - 1` so the winning server row overwrites the stale local one.
    #[serde(default)]
    pub min_superseded_seq: Option<i64>,
}

#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct PullSummary {
    pub pages: usize,
    pub received: usize,
    pub applied: usize,
    pub kept_local_dirty: usize,
    pub next_seq: i64,
    pub last_server_time: Option<String>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct SyncCycleReport {
    pub push: PushSummary,
    pub pull: PullSummary,
    pub clock_skew_ms: u64,
    pub clock_skew_warning: bool,
    pub synced_at: String,
}

pub struct SyncClient {
    config: SyncClientConfig,
    agent: ureq::Agent,
}

/// Validates the sync base URL before any authenticated request can be built.
/// HTTPS is required everywhere; cleartext HTTP is limited to loopback so local
/// integration tests and on-device development servers cannot leave the machine.
pub fn validate_server_url(server_url: &str) -> Result<String, SyncError> {
    let trimmed = server_url.trim().trim_end_matches('/');
    if trimmed.is_empty() {
        return Err(SyncError::InvalidConfig(
            "server_url cannot be empty".into(),
        ));
    }
    let parsed = Url::parse(trimmed).map_err(|e| {
        SyncError::InvalidConfig(format!("server_url must be an absolute URL: {e}"))
    })?;
    let Some(host) = parsed.host() else {
        return Err(SyncError::InvalidConfig(
            "server_url must include a host".into(),
        ));
    };
    let loopback_host = match host {
        Host::Ipv4(ip) => ip.is_loopback(),
        Host::Ipv6(ip) => ip.is_loopback(),
        Host::Domain(domain) => domain.eq_ignore_ascii_case("localhost"),
    };

    match parsed.scheme() {
        "https" => Ok(trimmed.to_string()),
        "http" if loopback_host => Ok(trimmed.to_string()),
        "http" => Err(SyncError::InvalidConfig(
            "server_url must use https; cleartext http is allowed only for loopback test servers"
                .into(),
        )),
        scheme => Err(SyncError::InvalidConfig(format!(
            "unsupported server_url scheme '{scheme}'; use https"
        ))),
    }
}

/// Validates a new server URL BEFORE persisting sync configuration, so a rejected
/// address never replaces a working one in `sync_state` (CLI `--url`, settings forms).
pub fn update_sync_config_validated(
    store: &Store,
    server_url: Option<&str>,
    auth_token: Option<&str>,
    device_id: Option<&str>,
) -> Result<runecash_store::SyncState, SyncError> {
    if let Some(url) = server_url
        && !url.trim().is_empty()
    {
        validate_server_url(url)?;
    }
    Ok(store.update_sync_config(server_url, auth_token, device_id)?)
}

impl SyncClient {
    pub fn new(mut config: SyncClientConfig) -> Result<Self, SyncError> {
        config.server_url = validate_server_url(&config.server_url)?;
        validate_device_id(&config.device_id)?;
        let agent = ureq::AgentBuilder::new()
            .redirects(0)
            .timeout_connect(config.timeout)
            .timeout_read(config.timeout)
            .timeout_write(config.timeout)
            .build();
        Ok(Self { config, agent })
    }

    pub fn health(&self) -> Result<HealthResponse, SyncError> {
        let url = format!("{}/api/v1/health", self.config.server_url);
        let resp = self.agent.get(&url).call().map_err(map_ureq_error)?;
        let body = resp
            .into_string()
            .map_err(|e| SyncError::Transport(e.to_string()))?;
        serde_json::from_str::<HealthResponse>(&body)
            .map_err(|e| SyncError::Parse(format!("health JSON: {e}")))
    }

    fn verify_cycle_matches_client(&self, cycle: &SyncCycleToken) -> Result<(), SyncError> {
        if let Some(ref configured_url) = cycle.server_url
            && configured_url != &self.config.server_url
        {
            return Err(StoreError::SyncConfigChanged.into());
        }
        Ok(())
    }

    /// Pushes all pending non-rejected outbox entries in batches of up to 500 items.
    /// Removes acknowledged items ONLY when `local_rev` matches; marks rejected items with error metadata.
    pub fn push_outbox(&self, store: &Store) -> Result<PushSummary, SyncError> {
        let cycle = store.begin_sync_cycle()?;
        self.verify_cycle_matches_client(&cycle)?;
        self.push_outbox_with_cycle(store, &cycle)
    }

    fn push_outbox_with_cycle(
        &self,
        store: &Store,
        cycle: &SyncCycleToken,
    ) -> Result<PushSummary, SyncError> {
        let mut summary = PushSummary::default();
        let url = format!("{}/api/v1/sync/push", self.config.server_url);

        loop {
            if store.sync_config_version()? != cycle.config_version {
                return Err(StoreError::SyncConfigChanged.into());
            }
            let batch = store.pending_outbox_batch(MAX_BATCH_ITEMS)?;
            if batch.is_empty() {
                break;
            }

            let mut rev_map: HashMap<(SyncEntityType, String), i64> =
                HashMap::with_capacity(batch.len());
            let mut items: Vec<SyncEntityPayload> = Vec::with_capacity(batch.len());
            for entry in batch {
                rev_map.insert((entry.entity_type, entry.entity_id), entry.local_rev);
                items.push(entry.payload);
            }

            let req_body = SyncPushRequest {
                protocol_version: SYNC_PROTOCOL_VERSION,
                items,
            };

            let resp = self
                .agent
                .post(&url)
                .set(
                    "Authorization",
                    &format!("Bearer {}", self.config.auth_token),
                )
                .set("X-Device-Id", &self.config.device_id)
                .set("Content-Type", "application/json")
                .send_json(
                    serde_json::to_value(&req_body).map_err(|e| SyncError::Parse(e.to_string()))?,
                )
                .map_err(map_ureq_error)?;

            let body = resp
                .into_string()
                .map_err(|e| SyncError::Transport(e.to_string()))?;
            let push_resp: SyncPushResponse = serde_json::from_str(&body)
                .map_err(|e| SyncError::Parse(format!("push JSON: {e}")))?;

            summary.batches += 1;
            summary.last_server_time = Some(push_resp.server_time.clone());

            let mut acked = Vec::new();
            let mut rejected = Vec::new();
            let mut superseded_candidates: Vec<(SyncEntityType, String, i64)> = Vec::new();

            for item in &push_resp.results {
                let Some(&local_rev) = rev_map.get(&(item.entity_type, item.entity_id.clone()))
                else {
                    continue;
                };
                match item.status {
                    SyncPushResultStatus::Applied => {
                        summary.applied += 1;
                        acked.push((item.entity_type, item.entity_id.clone(), local_rev));
                    }
                    SyncPushResultStatus::Noop => {
                        summary.noop += 1;
                        acked.push((item.entity_type, item.entity_id.clone(), local_rev));
                    }
                    SyncPushResultStatus::Superseded => {
                        summary.superseded += 1;
                        acked.push((item.entity_type, item.entity_id.clone(), local_rev));
                        if let Some(seq) = item.server_seq {
                            superseded_candidates.push((
                                item.entity_type,
                                item.entity_id.clone(),
                                seq,
                            ));
                        }
                    }
                    SyncPushResultStatus::Rejected => {
                        summary.rejected += 1;
                        let code = item
                            .reason_code
                            .clone()
                            .unwrap_or_else(|| "rejected".to_string());
                        rejected.push((
                            item.entity_type,
                            item.entity_id.clone(),
                            local_rev,
                            code,
                            item.message.clone(),
                        ));
                    }
                }
            }

            let removed = store.finish_push_batch_for_cycle(cycle, &acked, &rejected)?;
            // A superseded item only converges via re-pull when its outbox row was actually
            // removed (local_rev matched). If the user edited the entity while the request
            // was in flight, the row survives with a newer local_rev and Pull LWW must keep
            // that newer local state instead of overwriting it with the server winner.
            for (entity_type, entity_id, seq) in superseded_candidates {
                if store.outbox_local_rev(entity_type, &entity_id)?.is_none() {
                    summary.min_superseded_seq = Some(
                        summary
                            .min_superseded_seq
                            .map_or(seq, |current| current.min(seq)),
                    );
                }
            }
            // Prevent infinite loop if server returned zero actionable items for the batch.
            if removed == 0 && rejected.is_empty() {
                break;
            }
        }

        Ok(summary)
    }

    /// Pulls all server changes with `server_seq > last_synced_seq` in paginated 500-item slices.
    pub fn pull_changes(&self, store: &Store) -> Result<PullSummary, SyncError> {
        self.pull_changes_from(store, None)
    }

    /// Pages are buffered across the whole cycle and applied in ONE topological transaction
    /// after the last page: a transaction whose account arrives on a later page (higher
    /// `server_seq`) must not fail a foreign-key check on an earlier page and pin the cursor
    /// forever. `last_synced_seq` advances only when every buffered change has committed.
    /// `start_override` restarts the cycle from an earlier sequence (superseded-push repair);
    /// the stored cursor never moves backwards.
    pub fn pull_changes_from(
        &self,
        store: &Store,
        start_override: Option<i64>,
    ) -> Result<PullSummary, SyncError> {
        let cycle = store.begin_sync_cycle()?;
        self.verify_cycle_matches_client(&cycle)?;
        self.pull_changes_with_cycle(store, &cycle, start_override)
    }

    fn pull_changes_with_cycle(
        &self,
        store: &Store,
        cycle: &SyncCycleToken,
        start_override: Option<i64>,
    ) -> Result<PullSummary, SyncError> {
        let state = store.get_sync_state()?;
        let stored_cursor = state.last_synced_seq.max(0);
        let mut cursor = start_override.map(|s| s.max(0)).unwrap_or(stored_cursor);
        let mut summary = PullSummary {
            next_seq: stored_cursor,
            ..Default::default()
        };
        let mut buffered: Vec<SyncPullChange> = Vec::new();

        let final_next_seq = loop {
            if store.sync_config_version()? != cycle.config_version {
                return Err(StoreError::SyncConfigChanged.into());
            }
            let url = format!(
                "{}/api/v1/sync/pull?since_seq={cursor}&limit={MAX_BATCH_ITEMS}",
                self.config.server_url
            );
            let resp = self
                .agent
                .get(&url)
                .set(
                    "Authorization",
                    &format!("Bearer {}", self.config.auth_token),
                )
                .set("X-Device-Id", &self.config.device_id)
                .call()
                .map_err(map_ureq_error)?;

            let body = resp
                .into_string()
                .map_err(|e| SyncError::Transport(e.to_string()))?;
            let pull_resp: SyncPullResponse = serde_json::from_str(&body)
                .map_err(|e| SyncError::Parse(format!("pull JSON: {e}")))?;

            summary.pages += 1;
            summary.received += pull_resp.changes.len();
            summary.last_server_time = Some(pull_resp.server_time.clone());

            let next_seq = pull_resp.next_seq.max(cursor);
            let has_more = pull_resp.has_more;
            let page_empty = pull_resp.changes.is_empty();
            buffered.extend(pull_resp.changes);

            if !has_more || page_empty || next_seq <= cursor {
                break next_seq;
            }
            cursor = next_seq;
        };

        let stats = store.apply_pulled_changes_for_cycle(
            cycle,
            &buffered,
            final_next_seq.max(stored_cursor),
        )?;
        summary.applied += stats.applied;
        summary.kept_local_dirty += stats.kept_local_dirty;
        summary.next_seq = stats.next_seq;

        Ok(summary)
    }

    /// Executes a complete Push -> Pull sync cycle (with optional offline bootstrap queueing)
    /// and updates `sync_state` including strict `> 60_000 ms` clock skew detection.
    pub fn sync_now(&self, store: &Store, bootstrap: bool) -> Result<SyncCycleReport, SyncError> {
        let cycle = store.begin_sync_cycle()?;
        self.verify_cycle_matches_client(&cycle)?;
        let sync_state = store.get_sync_state()?;
        if bootstrap || sync_state.last_synced_seq == 0 {
            // Queue local records on first connection so offline data merges cleanly via Push + Pull.
            if bootstrap || store.outbox_count()? == 0 {
                store.queue_all_for_bootstrap()?;
            }
        }

        let push = match self.push_outbox_with_cycle(store, &cycle) {
            Ok(p) => p,
            Err(e) => {
                let _ = store.record_sync_outcome_for_cycle(
                    &cycle,
                    None,
                    None,
                    None,
                    Some(&e.to_string()),
                );
                return Err(e);
            }
        };

        // When a push lost LWW to a server row at or below the stored cursor, a plain pull
        // (server_seq > cursor) would never deliver the winner. Restart this cycle one
        // sequence before the oldest such winner so the stale local row is overwritten.
        let pull_start = match push.min_superseded_seq {
            Some(seq) if seq <= store.get_sync_state()?.last_synced_seq.max(0) => {
                Some(seq.saturating_sub(1))
            }
            _ => None,
        };
        let pull = match self.pull_changes_with_cycle(store, &cycle, pull_start) {
            Ok(p) => p,
            Err(e) => {
                let _ = store.record_sync_outcome_for_cycle(
                    &cycle,
                    None,
                    None,
                    None,
                    Some(&e.to_string()),
                );
                return Err(e);
            }
        };

        let now_ms = now_utc_ms();
        let synced_at = now_utc_rfc3339_ms();
        let server_time = pull
            .last_server_time
            .as_deref()
            .or(push.last_server_time.as_deref());

        let (clock_skew_ms, clock_skew_warning) = match server_time {
            Some(st) => evaluate_clock_skew(now_ms, st)?,
            None => (0, false),
        };

        store.record_sync_outcome_for_cycle(
            &cycle,
            Some(&synced_at),
            Some(clock_skew_ms),
            Some(clock_skew_warning),
            None,
        )?;

        Ok(SyncCycleReport {
            push,
            pull,
            clock_skew_ms,
            clock_skew_warning,
            synced_at,
        })
    }
}

fn map_ureq_error(err: ureq::Error) -> SyncError {
    match err {
        ureq::Error::Status(status, resp) => {
            let text = resp.into_string().unwrap_or_default();
            if let Ok(env) = serde_json::from_str::<SyncErrorEnvelope>(&text) {
                SyncError::HttpStatus {
                    status,
                    code: Some(env.error.code),
                    message: env.error.message,
                }
            } else {
                SyncError::HttpStatus {
                    status,
                    code: None,
                    message: if text.is_empty() {
                        format!("HTTP status {status}")
                    } else {
                        text
                    },
                }
            }
        }
        ureq::Error::Transport(t) => SyncError::Transport(t.to_string()),
    }
}
