# SOC protected execution engine 0.2.0

Based on Nous Research Hermes Agent v1.0.7, commit 364f6582025d4c9c85690e1030924699f175b02d. See the upstream LICENSE and SECURITY.md. The root README links here. Upstream runtime, packaging, locks and notices are unchanged. The tag and health say 1.0.7 while project metadata says 1.0.6. Use the commit as authority.

## Fixture mode inventory

- contract.py is a byte copy of the SOC runtime/engine/contract.py module. Change it in SOC first. Compare with cmp before testing.
- server.py whitelists original APIServerAdapter health, detailed health and models. Capabilities is narrowed to the authenticated fixture route. POST /v1/soc/execute accepts v1 and v2 protected messages. Chat and runs would enable session and tool policies outside this contract. One slot by default, no queue, no retries. The HTTP handler owns worker cancellation.
- offline.py installs Python process and socket audit denials before worker imports. worker.py subclasses AIAgent to supply the joined system prompt, check final model input, substitute deterministic ChatCompletion objects at both provider call methods and restrict dispatch to test.echo. Hermes owns response processing and the tool loop. Every request gets a fresh process, cwd and home. Built-in tool registration can occur on import, but dispatch is restricted. Synthetic use only. No shell, skills, credentials, operational providers or persistent sessions are authorized.
- checks.py exercises original route guards with aiohttp request doubles and fixture policy with unittest. ready.py checks authenticated discovery. Dockerfile extends an upstream runtime with provenance, skips the interactive entrypoint and uses UID 10001.

## Local qualification

Use a clean checkout without dotenv files, a disposable directory and a separate interpreter. Set PY to the absolute path of a provisioned Python 3.14 interpreter with pinned upstream dependencies including aiohttp, openai, pydantic, psutil, ruamel.yaml and snowballstemmer. Run from the repository root. No personal CLI setup.

```sh
umask 077
D=$(mktemp -d)
"$PY" -c 'import secrets; print(secrets.token_hex(24))' > "$D/key"
env -i HOME="$D" HERMES_HOME="$D/check" PATH=/usr/bin:/bin "$PY" -B -m soc_engine.checks
env -i HOME="$D" HERMES_HOME="$D/state" PATH=/usr/bin:/bin SOC_ENGINE_KEY_FILE="$D/key" "$PY" -B -m soc_engine.server
```

The foreground listener binds 127.0.0.1 port 8097. Use the same key file for the SOC loopback test. Run python -B -m soc_engine.ready with that key path in SOC_ENGINE_KEY_FILE. Stop the listener after testing. The bind override 0.0.0.0 is reserved for the private Compose network. Do not expose ports. The service key must be random ASCII alphanumeric, at least 32 characters. Keep it outside both repositories. Temporary adapter databases are separate from worker state.

A01 ran source checks and loopback on a compatibility interpreter (3.11.9 with isolated dependency additions). The supported 3.14 environment, image, non-root mount permissions and resource limits still need qualification. For an authorized future build use this directory's Dockerfile with the repository root as context and HERMES_BASE set to a reviewed digest-pinned upstream runtime containing /etc/hermes/image-provenance.json. No digest is assumed. The runtime must already have the required extras. No s6 bootstrap or automatic dependency repair runs.

## Upgrade procedure

Keep the original pin until a reviewed upgrade branch exists. Compare APIServerAdapter route registration, authentication, store cleanup, capabilities, AIAgent prompt and invocation methods, _execute_tool_calls, ToolRegistry, plugin discovery and retry and compression settings against the new source. Reapply only this directory, review the lock, compare contracts and rerun checks plus SOC loopback and rejection tests. The private-method overrides are version-sensitive. No production parity, external egress, live usage, durable run events, server-side schema guarantee or live cancellation guarantee is claimed.

## A02 sealed build and acceptance

The adapter and README link are the only fork changes. The v2 schema is copied from SOC. attempt.py exercises one original AIAgent turn with protected history, explicit limits, no model tools and synthetic completions. It restores outer whitespace trimmed by upstream and rejects every other divergence before substituting the response. The parent supports both protocols, rejects duplicate IDs in process for 900 seconds and limits active workers via SOC_ENGINE_CONCURRENCY (1–8, default 1, no queue). A restart loses this fence. The caller must fence and reconcile uncertain attempts. check_runs.py runs stock lifecycle handlers on a separate temporary listener with synthetic agent construction. Stock Runs are never mounted by server.py.

verify_build.py checks the exact upstream project and lock hashes, six Linux pins and, in image mode, provenance. Use this sequence only during an authorized provisioning stage on a clean Linux builder. It requires the pinned PM toolchain and caches or permission to download dependencies. Use a disposable working directory and an existing CPython 3.14 with SQLite 3.51.3 or newer. The test interpreter in A02 did not meet these requirements.

```bash
set -eu
H=$PWD
PIN=364f6582025d4c9c85690e1030924699f175b02d
git diff --exit-code "$PIN" HEAD -- . ':(exclude)soc_engine' ':(exclude)README.md' ':(exclude).github/workflows/soc-engine.yml'
python3.14 -B -m soc_engine.verify_build --source-only
umask 077
D=$(mktemp -d)
python3.14 -m pm.build_env --source "$H" --python "$(command -v python3.14)" \
  --cache "$D/uv-cache" --out "$D/venv" --no-install-project --sealed --all-extras --record-selection
PY=$D/venv/bin/python
"$PY" -B -m soc_engine.verify_build
for mod in checks check_runs; do
  env -i HOME="$D" HERMES_HOME="$D/$mod" PATH=/usr/bin:/bin "$PY" -B -m "soc_engine.$mod"
done
"$PY" -c 'import secrets; print(secrets.token_hex(24))' > "$D/key"
env -i HOME="$D" HERMES_HOME="$D/state" PATH=/usr/bin:/bin SOC_ENGINE_KEY_FILE="$D/key" \
  SOC_ENGINE_CONCURRENCY=2 "$PY" -B -m soc_engine.server
```

Use the adjacent SOC A02 acceptance commands from a second shell with the same temporary key file. Stop the foreground process after acceptance. No model credentials or personal home should be available. The process audit hook is defense in depth. Require network isolation and filesystem confinement.

For an upstream base build in an authorized environment, use the unmodified commit and stamp it before building. The pinned upstream Dockerfile uses pm.build_env with sealed all-extras installation. Use an approved builder and supply a reviewed registry digest after provenance, SBOM, license, dependency and image review. A mutable local tag alone will be rejected.

```bash
set -eu
PIN=364f6582025d4c9c85690e1030924699f175b02d
test "$(git rev-parse v1.0.7^{commit})" = "$PIN"
test -z "$(git status --porcelain)"
ENGINE_REV=$(git rev-parse HEAD)
COMMIT_DATE=$(git show -s --format=%ct "$PIN")
BASE=$(mktemp -d)
git archive "$PIN" | tar -xf - -C "$BASE"
(cd "$BASE" && python3.11 scripts/write_install_stamp.py --output install-stamp.json \
  --commit "$PIN" --commit-date "$COMMIT_DATE" --branch v1.0.7 --base-version 1.0.7 --distance 0 \
  --distribution docker --update-mechanism external --source local)
DOCKER_BUILDKIT=1 docker build --target runtime -t "hermes-pinned:$PIN" "$BASE"
# After independent review and digest assignment in the approved build system
: "${HERMES_BASE:?set reviewed repository@sha256 digest}"
docker image inspect "$HERMES_BASE" >/dev/null
DOCKER_BUILDKIT=1 docker build --build-arg HERMES_BASE="$HERMES_BASE" -f soc_engine/Dockerfile -t "soc-hermes-engine:$ENGINE_REV" .
docker run --rm --network none --entrypoint /opt/hermes/.venv/bin/python "soc-hermes-engine:$ENGINE_REV" -B -m soc_engine.verify_build --image
docker image inspect "soc-hermes-engine:$ENGINE_REV" --format '{{.Config.User}} {{json .Config.Entrypoint}}'
```

Require a build context free of local credentials and configuration. Validate UID 10001 read access to the key via managed secret provisioning, writable temporary directories, cold start, readiness, shutdown, concurrency and memory use with the SOC overlays. The upstream volume at /opt/data is masked with tmpfs by the A02 layer. Default concurrency 1 is deliberate under the evaluation memory cap. The two-worker overlap test uses a host listener with concurrency 2. Supported installation, image scan and deployment remain pending.

## A03 qualification and private startup

Revision `585258b31f55aa423eadcd684dddfda1ce9e46b8` was exercised with SOC V2 at `9dbfdde02e5d`. Only the synthetic development image ran. The sealed 3.14 image above remains a release gate. The development build used a Python 3.11 slim base, installed local distributions and the tracked local runtime catalog. It lacks sealed provenance. Never tag it for release.

The worker disables both ordinary retries and the separate upstream automatic recovery ladder. V2 executes one original turn with deterministic responses, including fixture-only Registry evidence, temporal Recon and protected host echo cases. V1 alone permits an internal echo loop. Keep the adapters scoped to synthetic data. The parent emits fixed-schema JSON through `soc.execution`. A successful readiness probe confirms authenticated discovery of both versions. Require a separate completion probe. SOC owns unknown completion handling and the durable fence.

After verifying provenance and digest and preloading the **sealed** image into the isolated Docker daemon, use the following in a fresh shell from the adjacent SOC root. Provide `SOC_ENGINE_KEY_FILE` as a host path to a fresh independent 32–256 character random alphanumeric secret readable by container UID 10001, and `SOC_ENGINE_IMAGE` as the approved image reference with its registry digest. Supply the reviewed SOC configuration separately. This starts only the engine.

```bash
set -eu
: "${SOC_ENGINE_KEY_FILE:?}" "${SOC_ENGINE_IMAGE:?}"
export SOC_ENGINE_KEY_FILE SOC_ENGINE_IMAGE
export AISOC_RUNTIME_BACKEND=native AISOC_RUNTIME_HERMES_ENABLED=false AISOC_RUNTIME_ROUTES='{}'
candidate() {
  docker compose -p hermes-rc-review --env-file /dev/null -f docker-compose.yml \
    -f infra/compose/privacy-network.override.yml -f infra/compose/hermes-evaluation.override.yml \
    -f infra/compose/hermes-runtime.override.yml --profile hermes-eval "$@"
}
candidate config --format json | python3 scripts/hermes_acceptance/verify_compose.py
candidate up --no-deps --no-build --pull never --wait -d agent-engine
candidate exec -T agent-engine /opt/hermes/.venv/bin/python -B -m soc_engine.ready
candidate stop -t 25 agent-engine
```

The overlay sets the private bind address and mounts the key at `/run/secrets/engine_key`. Do not publish 8097. Keep the 1 CPU, 1 GiB, 64 PID and single-worker settings for fixture measurements only. The disposable acceptance project in the SOC A03 guide has its own internal application network and credentials. Use it for local tests, never a deployment network.

## A04 local inference exception

The default listener and Compose service remain offline fixtures. For synthetic inputs only, add `AISOC_ENV=test SOC_ENGINE_LOCAL_MODEL=qwen3:1.7b` to the isolated server command above. Use a preinstalled local model. Verify the local model name and digest before starting. The test listener refuses non-loopback binds, v1, missing or different model headers, production markers and unsupported models. Use the SOC A04 runner with the matching key and local model. Discovery advertises `soc_v2.local_model` in place of the synthetic provider flag.

A disposable worker checks Hermes message assembly and signals one inference over its private pipe. The parent reconstructs the validated input and sends it to the fixed loopback Ollama chat route on port 11434 without redirects, proxies, tool declarations or credentials. It checks completion, identity and usage before returning text to Hermes. Maximum 24 admissions per listener, 90 seconds per inference or the shorter attempt deadline, 2,048 output tokens, 12,288 context tokens, no model retries. Restart resets the in-memory limits. Client cancellation reaps the worker but cannot prove that a provider stopped. No production endpoint, persistence, model download or autonomous tool execution is enabled by this test.

With local inference enabled, concurrency must be one. Authenticated discovery and the provider call both check that the installed tag matches the qualified digest in local_model.py using a two-second metadata request. Discovery returns 503 when metadata is unavailable, the digest differs or the admission budget is exhausted. This verifies availability on disk, not GPU residency or successful generation. The default listener never probes Ollama.

## A05-RC operational mode

Use the **upstream base build** block above on the authorized builder. The earlier host-venv exercise is optional. Python 3.11 can write the JSON stamp without installing anything. The untouched upstream runtime uses Debian trixie by digest, signed APT indexes, checksum-verified SQLite 3.53.4, PM Python 3.14.9, uv, Chromium, Node/npm, pnpm, ffmpeg, ripgrep, s6, native compilers, locked Python extras and the frontend workspaces. Allow the upstream Dockerfile and lockfile origins through approved caches with TLS verification. Retain BuildKit layers. The runtime stage includes the SQLite, python_deps, icons, frontend_build and webapp_build outputs. Keep the generated stamp in the base context. Never substitute the all-zero fallback. The marker version follows upstream project metadata 1.0.6. The release tag, commit and stamp identify 1.0.7.

Inspect the base SBOM, OS packages, PM selection, stamp, sealed environment and registry manifest before setting HERMES_BASE. Load the reviewed repository digest into the builder. Verify the child image the same way and provide its actual repository digest as SOC_ENGINE_IMAGE to the SOC operator. Neither a local image ID nor a tag is a registry digest. The child layer copies only adapter modules, uses UID/GID 10001 and checks all three lock/project hashes, six pinned packages, interpreter, SQLite floor, stamp and Docker provenance before starting. The upstream entrypoint is replaced. No first-boot installers are needed.

SOC_ENGINE_MODE defaults to fixture. The production overlay sets operational, binds internally on port 8097, sets concurrency one and supplies SOC_ENGINE_KEY_FILE. This mode refuses local inference, fixture capabilities and V1 requests. A bearer-authenticated V2 attempt with X-SOC-Provider set to soc must match the offline worker's assembled turn before the engine sends the attempt UUID followed by a newline. SOC then calls its existing protected provider once and posts the projected V2 result on a second authenticated connection to /v1/soc/result. Identity, usage and token bounds are checked before the private pipe resumes. SOC checks the final worker response against the exact submitted result before DLP restoration. This internal handshake exposes no model token stream or callback URL. Keep direct connections to a single engine instance. Connection loss after admission can leave billing uncertain. Reconcile in SOC before retrying.

The operational overlay in Agentic_SOC is separate from the earlier evaluation overlays. Require a dedicated read-only key, internal network, disposable tmpfs and no host ports. Readiness checks discovery only. Server acceptance must also test worker startup, timeouts, cancellation, restart and a controlled protected completion. Local evidence covers 14 offline checks, source hashes, stamp generation and a real loopback worker with one mocked SOC provider response. Sealed image construction, credential permissions, resource limits and live providers remain unverified.

## A05.1 and A05.2 contract

Require byte parity with Agentic_SOC via its scripts/check_engine_contract.py --hermes PATH. The V2 catalog has 27 entries including the legacy specialist slot. Require explicit workspace, profile and role selection in SOC. One protected nonstreaming turn per attempt, including projected copilot history when allowed. SOC owns prompts, business validation, tools, retry decisions and provider credentials. Keep streaming on the native path. Never retry a lost provider result on the basis of readiness alone. See the SOC A05-workloads matrix for scope. The sealed build procedure above still applies. Synthetic worker checks do not certify a production image or provider.

Require the SOC engine / protected-runtime job on main and pull requests. It uses the locked PM core environment, source pin checks, offline worker checks and stock loopback Runs tests. Sealed image verification remains separate.
