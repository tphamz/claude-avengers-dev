# Authenticated inference qualification

Scope is a disposable, fixed arithmetic repair using existing subscriptions. Keep
the CLI and its credentials in the trusted supervisor. Never move credentials
or network access into the worker. No general proxy, user prompt, project
content, grant, deployment, product approval or change to Fleet. No paid API.

1. Reuse the offline macOS policy and actual denial probes as mandatory preflight.
   Run a fixed isolated Python worker with only fresh scratch, minimal environment,
   closed descriptors, bounded pipes and a deadline. It must demonstrate private
   canary and network denial itself, then request a fixed operation. Check its
   precise request and exit before any provider call. No worker-controlled data
   enters the prompt or selects a provider. Use a second similarly sandboxed
   process to consume the validated response and independently check the repair.
2. A one-shot trusted parent invokes only a preselected native installed CLI,
   from an empty directory. Require explicit live opt-in and exact subscription
   status in a minimal allowlisted environment. Reject API/routing overrides.
   Reuse relevant preflight checks from smoke-fleet-provider. Disable tools,
   hooks, MCP, plugins and config where supported, use Claude strict MCP,
   --tools "" and empty setting sources, Codex --ignore-user-config --ignore-rules
   --ephemeral read-only, shell and web disabled. No credential reads by our
   code, no copying profiles. Fixed public question asking for one digit, only
   the correct digit crosses back. Bound output, time and process group cleanup.
   Never log raw streams or secrets. No retry. Distinguish simulation from
   live evidence. Record code, policy, binary and challenge digests and results.
3. Offline negative tests for malformed frames, bypasses, provider failure,
   limits, missing auth, environment leaks and real macOS sandbox simulation.
   Document the trust boundary. CLI routing is trusted, no OS endpoint allowlist
   or containment of the authenticated CLI itself is claimed. Keep broader
   release held where unverified. Codex reviews and runs full suite, CI and
   checks operator study evidence. No live trial without applicable approval.
