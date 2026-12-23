---
name: renderverse-development
description: Set up, validate, or resume RenderVerse development across Codex Cloud and a Windows/WSL2 NVIDIA worker. Use for project handoffs, API or UI changes, GPU rendering validation, and Phase 2 planning.
---

# RenderVerse development

RenderVerse (SEC24ITS0679) aims to let students, researchers, and independent developers share idle consumer GPUs for Blender rendering and ML training. Commit `83a284c` adds a cancellation endpoint and UI, configurable backend addressing, and upload validation to the React/Vite and FastAPI/SQLite prototype.

## Validate the current checkout

- Run `git status -sb` and read `README.md` and `ARCHITECTURE.md`. Compare setup docs against `backend/main.py`, `backend/Dockerfile`, and the frontend network calls.
- In `backend`, start the Cloud API with `.venv/bin/uvicorn main:app --host 127.0.0.1 --port 8000`. In `frontend`, run `npm run dev -- --host 127.0.0.1 --strictPort`. Reuse healthy processes. Run `.venv/bin/python -m pytest` in `backend` and `npm run build` and `npm run lint` in `frontend`.
- Verify a live WebSocket handshake with a client ID of at least six characters and check that an empty `POST /render` returns HTTP 422. On `83a284c`, four API tests and the frontend build passed. Frontend lint flagged an unused React import. The UI defaults to the browser hostname on port 8000. Use `VITE_BACKEND_HOST` and `VITE_BACKEND_PORT` for a separate backend.
- Run real Blender jobs on the NVIDIA Windows/WSL2 worker with GPU-enabled Docker and `renderverse-node:5.2`. Use the tracked `test_scene.blend` as a smoke-test fixture. Test output artifacts and queue or cancellation behavior on the worker where supported. Cloud has no visible NVIDIA device.

## Reconcile the Windows and Cloud copies

The Windows checkout at `E:\Renderverse` and the Cloud checkout were aligned at `83a284c`. For future changes, compare the branch, commit, and working changes with GitHub before copying files. Share example configuration with placeholder values, and use environment settings for secrets. Recreate Python and Node dependencies from setup instructions. Treat the database, render outputs, and Docker images as separate data or runtime artifacts.

## Phase 2

Validate a real Phase 1 render and active-job cancellation on the NVIDIA worker first. Before allowing external uploads or running third-party training code, verify authenticated job ownership, archive validation, per-job filesystem isolation, limited or disabled networking, and CPU, memory, storage, and runtime controls. Add GPU monitoring and verify the effective limits on supported hardware. Start with one trusted ML workload on one worker, then expand training frameworks, artifact storage, and queue coordination as the interfaces stabilize.
