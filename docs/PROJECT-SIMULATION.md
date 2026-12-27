# Project Agent beta simulation

Use an isolated fixture and the [alpha request format](PROJECT-AGENT.md)
with explicit supervision. Use a separate request file outside the fixture.
The simulator inventories declared sources and audits instructions. It models
task success by default. It never executes the graph, invokes a provider,
checks out code, grants approval or verifies a real milestone.

```sh
sim=plugins/codex/skills/avengers-project/scripts/simulation.py
python3 -I -B "$sim" run "$ROOT" "$REQUEST" --limit 1
python3 -I -B "$sim" status "$ROOT" "$REQUEST" --markdown
python3 -I -B "$sim" pause "$ROOT" "$REQUEST"
python3 -I -B "$sim" resume "$ROOT" "$REQUEST"
```

JSON is the default. Inspect the stop reason even on a successful command.
Each run admits up to three objectives by default (1–20). Pause takes effect
between objectives. Other controls require the private lock to be free.
Keep the project ID stable. State and receipts live under
`~/.avengers-project-simulations` by physical directory identity and use
Fleet's local authentication keys under `~/.avengers-fleet-keys`.
Keep both outside the project. Use a fresh fixture directory for a new trial.
Local authentication does not protect against the account owner or rollback.

Inject a failure with `--fault ID:TYPE` on run or resume. Types are defect,
review, check, provider, conflict (integration only) and unknown. Faults apply
only within that invocation. Known failures hold dependents. Use `--retry ID`
once per failed contract. A changed input invalidates its consumers and descendants.
After interruption, recover reconciles a saved receipt. For a missing receipt
or synthetic unknown result, abandon explicitly discards the uncertain attempt
before a separate run. Neither action implies success. A known failure stays
held if the original inputs return. A retry without a receipt can be explicitly
retried after abandonment. An unknown retry with a receipt consumes the
allowance and keeps the original failure held. Use a corrected contract or
a fresh fixture for further experiments. Resolve unknown outcomes before
resuming paused work.

From the checkout run `python3 -I -B tools/benchmark-project.py` for five
temporary trials with two independent objectives and one join. Serial counts
one batch per task. Manual graph counts Fleet batches per objective in fixture
order. Project runs the persisted loop. Only project includes audit and storage
overhead. Starts are modeled invocation counts. Timings measure local Python
work only. This fixture has one unit per objective and cannot demonstrate
parallel speedup, real review quality, token savings or human effort.
