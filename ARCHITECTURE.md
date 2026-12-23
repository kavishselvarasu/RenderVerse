# RenderVerse · architecture and release decisions

## What the board can verify

Docker limits which files, processes and network connections a render can use. Containers still share the worker kernel and NVIDIA driver. A parser or driver defect could compromise the worker. A worker administrator can inspect scenes, datasets and models. Treat both parties as trust decisions. The current release target is a supervised private pilot with trusted projects on a dedicated worker.

## Current request path

1. React uploads a scene or archive to one FastAPI process. The API checks the origin, configured key and declared body length before parsing. After parsing it validates render settings and copies at most 500 MiB by default into a server-created directory. ZIP extraction allows 500 entries and 1 GiB expanded by default. Scene signatures are a preliminary format check.
2. Each browser job uses a random ID and a separate random token. The first WebSocket message carries the token. Only a matching token receives job events. Cancellation also requires that token and the owner's worker key when configured. The UI waits for the render response to confirm cancellation.
3. A single process serializes renders. Blender loads the selected scene with embedded auto-execution disabled. Its generated configuration is outside the extracted project. FFmpeg receives only frames. Each container has read-only input and a dedicated writable output directory. The host checks expected filenames and signatures before delivery.
4. SQLite records job status. An individual pilot key enables private result retrieval for completed renders. A separate SQLite catalog maps an owner fingerprint to random artifact IDs. The browser holds keys in memory. The worker checks ownership and expiry on every retrieval. A full store leaves the immediate download available. The sweeper retries expiry every five minutes while running.

## Threats and release gates

| Risk | Implemented for the private pilot | Before wider access |
| --- | --- | --- |
| Stolen keys, cross-user access and log disclosure | Exact browser origins, per-job capability, owner checks, no browser build-time secret, private responses | HTTPS/WSS, OIDC with short-lived scoped tokens, revocation, socket admission limits, audit trails and log redaction. Protect the host against DNS rebinding. |
| Large, compressed or malformed inputs | Content length, upload and extraction budgets, duplicate and link rejection, explicit main scene | Rate-limit and cap concurrent uploads at a gateway before multipart parsing. Put staging and outputs on quota-limited volumes. Isolate parsers and reject unsupported formats before scheduling. |
| Container escape and data exposure | Non-root user, read-only root, no network, dropped capabilities, no privilege escalation, isolated mounts, no Docker socket inside jobs | Separate the public API from the Docker controller. Use dedicated patched hosts or disposable VMs with supported GPU isolation. Keep personal files, credentials and other tenants off workers. Require image provenance, digest pins, verified Blender archives and continuous patching. |
| Resource exhaustion and orphan jobs | One slot, CPU, RAM, PID and temporary storage limits, per-process deadlines, cancellation, output checks | Enforce disk quotas during execution, reconcile containers after crashes, persist leases and implement backpressure. Docker RAM limits do not cap VRAM. Add device assignment, VRAM admission, thermal monitoring and a host stop switch. |
| Malicious or unreliable providers | Operator-managed worker only | Vetted hosts, signed task assignments, mutually authenticated connections, integrity checks and repeatable verification jobs. Encryption in transit cannot hide plaintext from the executing host. |
| Sensitive results, licensing and retention | Key-scoped downloads, expiry checks and bounded retained data | Encrypted storage, deletion on request, orphan cleanup after power loss, backup policy, consent and dataset, model and asset licensing. Disable guest access and plan key rotation before inviting users. |
| Untrusted training code and dependencies | No user Python execution endpoint | Begin with operator-built training templates. Isolate custom programs on disposable infrastructure, restrict package sources, remove secrets and host mounts, block egress, and validate non-executable model formats. Review abuse reporting, quotas and incident response before onboarding strangers. |

The API still controls the local Docker daemon. Anyone with daemon access has substantial host privileges. The process-local queue and rate limits require one API process. The current key scheme is appropriate only for a small managed group. A stopped worker can leave temporary files or expired artifacts on disk until recovery.

## Recommended launch sequence

**Private website first.** Run one university-controlled GPU worker with a small set of approved scenes. The requester needs a browser. Docker, Blender, FFmpeg and NVIDIA support belong on the provider machine. Record completion rates, queue time, execution time, cancellation latency, peak VRAM, output quality and failed cases. Separate cold and warm trials.

**Hosted service next.** Put identity, quotas and job metadata behind an HTTPS gateway. Use short-lived scoped uploads to private object storage, a durable queue and outbound-only worker connections. Workers claim time-limited leases, publish progress, and upload results to a job-specific destination. Use idempotent finalization and retry only when the previous lease has expired. Release an installer for providers with explicit resource and availability controls. A provider can stop accepting work without losing an in-progress job.

**Blender add-on and editor clients.** Keep one versioned job API. A Blender add-on can pack assets, submit the active scene and retrieve frames. A CLI can submit a selected project from a VS Code task, stream logs, cancel, and download artifacts. Preview the upload manifest and exclude .env files, credentials, Git metadata and unrelated files. A website, add-on and extension all use the same job IDs and authorization.

**ML training.** Start with a fixed PyTorch classification template. The user selects a dataset, model and hyperparameters, then requests CPU or GPU, minimum VRAM and a time budget. A scheduler matches a compatible worker. Training runs remotely and returns metrics, checkpoints and model weights. Verify a downloaded model with a repeatable inference test. Later, an editor command can submit a reviewed source bundle with a dependency lock and entry point. Interactive notebooks need separate session isolation, authentication and idle shutdown. Remote execution does not turn a laptop GPU into a transparent local device.

**Multi-node pilot.** Test worker loss, retries, cancellation, wrong outputs and data deletion before introducing public provider registration. Measure end-to-end time including dataset transfer against local CPU and local GPU baselines. Report hardware, software, data sizes, failures and variance with the paper.
