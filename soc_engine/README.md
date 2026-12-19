# SOC fixture engine 0.2.0

Based on Nous Research Hermes Agent v1.0.7, commit 364f6582025d4c9c85690e1030924699f175b02d. See the upstream LICENSE and SECURITY.md. All additions live here. No upstream files, package metadata, lock or notices changed. The tag and health say 1.0.7 while project metadata says 1.0.6. Use the commit as authority.

## Patch inventory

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

Only the soc_engine directory differs from the release. The v2 schema is copied from SOC. attempt.py exercises one original AIAgent turn with protected history, explicit limits, no model tools and synthetic completions. It restores outer whitespace trimmed by upstream and rejects every other divergence before substituting the response. The parent supports both protocols, rejects duplicate IDs in process for 900 seconds and limits active workers via SOC_ENGINE_CONCURRENCY (1–8, default 1, no queue). A restart loses this fence. The caller must fence and reconcile uncertain attempts. check_runs.py runs stock lifecycle handlers on a separate temporary listener with synthetic agent construction. Stock Runs are never mounted by server.py.

verify_build.py checks the exact upstream project and lock hashes, six Linux pins and, in image mode, provenance. Use this sequence only during an authorized provisioning stage on a clean Linux builder. It requires the pinned PM toolchain and caches or permission to download dependencies. Use a disposable working directory and an existing CPython 3.14 with SQLite 3.51.3 or newer. The test interpreter in A02 did not meet these requirements.

```bash
set -eu
H=$PWD
PIN=364f6582025d4c9c85690e1030924699f175b02d
git diff --exit-code "$PIN" HEAD -- . ':(exclude)soc_engine'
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
BASE=$(mktemp -d)
git archive "$PIN" | tar -xf - -C "$BASE"
(cd "$BASE" && python3.14 scripts/write_install_stamp.py --output install-stamp.json \
  --commit "$PIN" --branch v1.0.7 --base-version 1.0.7 --distance 0 \
  --distribution docker --update-mechanism external --source local)
docker build --target runtime -t hermes-pinned:1.0.7 "$BASE"
# After independent review and digest assignment in the approved build system
: "${HERMES_BASE:?set reviewed repository@sha256 digest}"
docker build --build-arg HERMES_BASE="$HERMES_BASE" -f soc_engine/Dockerfile -t soc-hermes-engine:0.2.0 .
docker image inspect soc-hermes-engine:0.2.0 --format '{{.Config.User}} {{json .Config.Entrypoint}}'
```

Require a build context free of local credentials and configuration. Validate UID 10001 read access to the key via managed secret provisioning, writable temporary directories, cold start, readiness, shutdown, concurrency and memory use with the SOC overlays. The upstream volume at /opt/data is masked with tmpfs by the A02 layer. Default concurrency 1 is deliberate under the evaluation memory cap. The two-worker overlap test uses a host listener with concurrency 2. Production installation, image scan, container execution and deployment remain pending.
