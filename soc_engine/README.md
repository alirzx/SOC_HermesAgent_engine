# SOC fixture engine 0.1.0

Based on Nous Research Hermes Agent v1.0.7, commit 364f6582025d4c9c85690e1030924699f175b02d. See the upstream LICENSE and SECURITY.md. All additions live here. No upstream files, package metadata, lock or notices changed. The tag and health say 1.0.7 while project metadata says 1.0.6. Use the commit as authority.

## Patch inventory

- contract.py is a byte copy of the SOC runtime/engine/contract.py module. Change it in SOC first. Compare with cmp before testing.
- server.py whitelists original APIServerAdapter health, detailed health and models. Capabilities is narrowed to the authenticated fixture route. POST /v1/soc/execute accepts v1 protected messages. Chat and runs would enable session and tool policies outside this contract. One slot, no queue, no retries. The HTTP handler owns worker cancellation.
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
