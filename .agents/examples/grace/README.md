# GRACE example model

All identifiers, paths, and values are fictional and must be adapted to your
project. See the [GRACE guide](../../guides/grace.md) for the full contract,
rigor profiles, CLI, and limits.

These files are a structural example copied into `.agents/grace/` beside a
trusted `verification.json`:

- `config.json` selects `standard` rigor and points to the four model files.
- `requirements.json` maps `R-EX-01` to a prototype path and anchor.
- `log-schema.json` declares three checkout events and their classifiers/data.
- `contracts.json` asserts the requirement over structured log events.
- `scenarios.json` binds `R-EX-01` to the full-tier policy check
  `e2e_checkout` and contract `C-EX-01`.

The target project also needs a tracked prototype at `prototypes/checkout.md`
with a `## Checkout total` heading, a module header in a tracked file under
`src/`, and an `e2e_checkout` policy check whose command prints valid JSONL
events. After adding headers, refresh generated agent context, then stage and commit
the generated context files before running `check`/`graph` (standard/strict
require tracked context):

```sh
python3 .agents/tools/grace.py context --write
git add src/AGENTS.md
git commit -m "Refresh GRACE context"
python3 .agents/tools/grace.py check
python3 .agents/tools/grace.py graph --format markdown
```

Example module header:

```text
# <grace-module id="shop.checkout" purpose="Compute checkout totals">
# <keyword>checkout</keyword>
# <requirement ref="R-EX-01"/>
# <trap>Tax applies after discount.</trap>
# </grace-module>
```

`verify.py run --profile full` validates the model, scenario logs, and
semantic contracts, and writes `grace-trace.json` beside the usual report and
evidence artifacts.
