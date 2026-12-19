# Early previews, preview links and installed surfaces

RuneCash previews are primarily **headless Rune artifacts** for mobile and **local Docker Compose** for server/MCP. There is no mandatory hosted web preview, CDN, or browser-based preview service.

## Early owner preview

**Share an early look through headless Rune frames/tree + scripted flow results, a local build/run, or a local Compose stack.** Offer it when the phase's screens/tests run or when the owner asks. Exposing anything publicly (tunnel, public VPS dev endpoint, shared link) requires the owner's explicit yes first; never expose agent API/MCP/DB publicly for a preview. Say which phase review has not run and disclose incomplete tests as in `SKILL.md` § The owner's preview. Deploying pushes follow review rules in `SKILL.md` § Deploying pushes and production promotions.

For mobile preview without the owner's device, provide:

- output directory with PNG frames + element-tree JSON + scenario scripts/names (person-facing artifacts beside runner scratch output; no secrets/real owner data);
- `just mobile-headless -- <scenario>` instructions so the owner can re-run on their machine;
- a short list of flows as actions with expected results and what's missing/unbuilt, and a note on supported widths/themes.

For server/MCP preview:

- local Compose instructions (`server/deploy/` with `.env` from example/test values, not production secrets);
- example API/MCP requests/checks with test data and expected responses (never production tokens/data);
- if a temporary public endpoint is needed, owner explicit yes, development data only, auth required, share only with owner, stop tunnel/server after; do not expose agent API/MCP/public DB.

## Local preview from a clean checkout

**Run local previews of finished phases from a worktree/checkout at the phase tag or closing commit**, not from the builder's moving tree. Setup takes one `git worktree add <preview-dir> <phase-tag>` command and dependency setup inside it; run server on its own port with development configuration and its own DB volume; run mobile headless scenarios/build from that checkout. Use the closing commit if the product skips phase tags. This prevents a preview server/binary from stopping or changing with the next build.

## Hosted/device check before owner preview

**Run the real journey before the owner tries a preview.** On local Compose/headless Rune or (if agreed) hosted development, use dedicated test data/accounts/tokens. Follow the main journey from first action to final result (e.g. offline add → sync push/pull; agent add transaction → confirmed → audit; multi-currency report). For a feature handling files/snapshot imports, use a fixture at largest accepted input size and check resulting data integrity/checksum/round-trip. Measure key steps (e.g. Quick Add interaction timing, sync batch round-trip) and compare with stated ceiling/expectations where applicable. Include journey, measurements/results and preview artifacts/link in preview message. Never use owner real financial data to stage a preview unless they explicitly ask to preview with their data; even then avoid screenshots holding secrets/real history in artifacts that outlive session.

## Promotion and installed surfaces

Go-live and broad UI changes require the full exploratory sweep (`checklist.md § 1`).

- **"Ready to test" means installed on every surface the owner holds, with nothing for the owner to do first.** A VPS serves the latest pushed/deployed containers; a phone serves its last installed build. These surfaces can diverge silently, so require your own green tests as above, a committed change, and every owner-used surface rebuilt/updated/installed with exact steps. Say which surfaces carry which build/version and which need restart/reload/reinstall. Finish the batch, or hand off what exists with its edges stated. Apply `delegation` for handoff side.
- **Mobile build identity:** include version/build id/commit; for device distributions give install command/steps and how to confirm the updated build (visible version or a changed string). Verify the owner device/surface actually carries the reviewed build when asked to confirm readiness, not just that a build artifact was produced. Keep offline data: update instructions should say to export a snapshot backup before a risky schema migration or carry a rollback/forward-fix note.
- **Server container identity:** say which commit/image digest is running per container; `runecash-api` health reports schema version; `runecash-mcp-*` configs (`origin`, mode) and token binding match; any config change requires restarting affected container via owner-approved deploy.
- **Don't announce a store/artifact as available until it serves/installs the reviewed version.** If a processing delay exists, say when it should appear, poll for version/build id, then confirm.
