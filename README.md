# PSD2Fusion

PSD2Fusion converts Photoshop PSD structure into a readable DaVinci Resolve/Fusion graph.

## Current development program

The active Goal is PSD compositing fidelity for blend modes, opacity, groups, and especially clipping, verified by deterministic fixtures and actual Fusion renders. Photoshop is optional historical evidence, not a required long-term runtime.

A fresh Codex/agent starts here:

1. `AGENTS.md`
2. `.control/current.json`
3. `.control/CURRENT_GOAL.md`
4. the current code/tests/evidence needed by `active_task_id`

Chat history is not required. The real PSD/PNG target is recorded in the Goal as read-only local input and is never committed.

Run repository-level offline checks with:

```powershell
pwsh -NoProfile -File .\scripts\check.ps1
```

## First usable conversion

Install dependencies and generate a Fusion composition:

```powershell
python -m pip install -e .
python -m psd2fusion path\to\art.psd --output path\to\art_fusion
python -m psd2fusion path\to\art.psd --output path\to\art_fusion --force
```

Output contains `PSD2Fusion.comp`, full-canvas RGBA derivatives under `assets/`, and `manifest.json`.

FIRST_USABLE output is not automatically Fusion pixel parity. The historical boundary is documented in `ARCHITECTURE.md`; the active parity contract is `.control/CURRENT_GOAL.md`.

## Practical native graph

The Resolve menu uses the practical converter, whose default `clean` graph uses
MultiMerge for editable layers and one Underlay per top-level folder. Loader
comments and the manifest preserve PSD names and paths. To convert directly,
or to request the older strict graph explicitly, run:

```powershell
python -m psd2fusion.practical path\to\art.psd -o path\to\output
python -m psd2fusion.practical path\to\art.psd -o path\to\strict-output --graph-style strict
```

The practical converter preserves clipping flags on both layers and groups.
A clipped group stays in the same sibling chain: it does not become a new
clipping base for the layers above it. Nested chains stay inside the group.
This uses the serialized PSD flag instead of the library's Photoshop preview
compatibility setting.

A newer conversion recipe or a different graph style writes to a versioned
sibling directory when a same-source output already exists. Older assets and
the Resolve comps that link to them are left in place. A verified matching
output is reused; incomplete or modified outputs are not silently replaced.

Clean mode uses native Fusion blend modes and keeps the existing labelled
Subtract/Divide approximations. PSD pixel parity is not guaranteed for every
blend mode, mask and clipping combination.

## DaVinci Resolve launcher

Install the per-user Resolve/Fusion menu launcher:

```powershell
pwsh -NoProfile -File .\scripts\install_resolve.ps1
```

Then run Workspace > Scripts > Comp > PSD2Fusion from Resolve's Fusion page. Integration details are in `docs/resolve-integration.md`.


### 0.5.2 clean import update

- A hidden clipping stack has one owning MultiMerge layer-enable switch; the
  final clipping matte remains active so re-enabling the layer restores its
  clipped members.
- The Resolve launcher uses a fresh host temporary request path instead of
  machine-specific scratch paths. The bridge log remains available.
- Import into an empty composition with a pre-existing unconnected MediaOut
  reuses the original **Index 0** output and its identity. The redundant newly
  pasted output is removed in the same Undo transaction. A connected original
  output/non-empty composition is refused.
- Native layout v5 reduces avoidable edge crossings by exchanging display
  slots inside the same row and existing folder annotation. Processing data,
  the canvas rail, and folder membership remain unchanged. Previous conversion
  outputs are retained; retranslation selects a versioned sibling.
- Validated in an isolated Resolve Studio 21.2.1.7 project with an existing
  unconnected Index 0, a connected-comp refusal, and real native 5K OFF→ON→OFF
  renders. The restored hidden output and enabled clipping reference were
  pixel-identical. This addresses the visibility/output contract, not full
  Photoshop/Clip Studio parity or editable native GroupOperator hierarchy.

### 0.5.3 folder annotation correction

Resolve's saved UnderlayInfo position is center X and **top Y**. The compiler
and native layout now use that host convention. Verified every intended
processing node lies within its saved folder rectangle after actual Resolve
import; unchanged native 5K output (bitwise RGB match to 0.5.2).
