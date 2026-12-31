# Editable PSD folder and section-rail candidate

Scope: preserve the practical native v0.5.3 rendering and expose PSD sections
for editing in Fusion. The user requires real nested groups where meaningful,
readable expanded views, one owning visibility switch, and a horizontal rail
of section Merge nodes with small consecutive leaf runs clustered in MultiMerge.
A lower GroupOperator count is not a product goal.

## Implementation contract

- Normal folder: isolated local transparent int8 canvas; real GroupOperator
  with one declared instance output; no source-specific grouping tricks.
- Pass Through folder: one native PipeRouter receiving the actual incoming
  backdrop; internal compositing and folder matte/opacity preserve the current
  recipe. One output, one input instance declaration. Parent render wires
  consume the actual internal terminal; native group output wire is displayed
  in collapsed Flow. The hidden folder switch is the internal owning FolderMerge,
  not both a folder bypass and a child bypass.
- Members and base of a clipping chain stay together under the owning PSD
  scope. The original base alpha is applied once at ClipMatte, and the section
  Merge is the owning switch. Child-local hidden states remain unchanged.
- Folder and clip sections form the horizontal Merge rail. Normal leaf runs
  may be clustered on the local transparent canvas and fed by one Merge;
  backdrop-dependent nonnormal runs remain native MultiMerge on the actual
  backdrop rather than silently changing blend calculations. Visible and hidden
  branches are laid out in their own PSD scopes. No folder Underlay imitation.
- The native host drops a parent connection to a Normal GroupOperator's
  MainOutput1 even when the declaration is serialized. The same nested fixture
  directly referencing the internal terminal renders exactly like v0.5.3.
  This is the existing legacy compiler's documented host contract.
- Existing strict preflight exclusions (notably non-100% pass-through and
  pass-through clipping groups) still apply. The grouped compiler does not
  silently support anything beyond the prior qualified semantic set.
- Saved assets remain separate; a changed graph/version creates a new output
  directory. Never rename a directory referenced by an earlier composition.

## Evidence at the candidate checkpoint

Real Resolve Fusion native exports / Saver (RGBA uint8, not theoretical pixel
comparison): two-level Normal and Pass Through with nonopaque backdrop and
Multiply are exact to the flat baseline. The initial Normal MainOutput1 direct
connection trial failed (MAE 39.213/255); internal terminal connection exactly
matched it when corrected. One native PipeRouter per pass-through group keeps
the visible boundary concise without changing pixels.

A production-size 5000x2812 test with 15 real nested GroupOperators and
editable section Merge rail matched the v0.5.3 PNG SHA-256 exactly. Single
owning SectionClip OFF/ON/OFF compared to the previous correct state was
exact in both ON and OFF images. No production assets are committed.

Two further source cuts at 2560x1440 and 2000x2700 showed RGB rounding
differences of at most 2 LSB out of 255 (mean RGBA absolute error 0.00475 and
0.00275 respectively); alpha exact. The grouped version with no section Merge
and the sectioned version were bit identical on both, isolating the remaining
difference to group realization rather than the section rail. These are not
claimed exact to the flat baseline. The practical result was accepted with this measured tolerance; do not report it as flat bit parity.

The fallback experiment sharing the former root transparent canvas produced
the same two minor differences; there is no evidence that a backdrop change,
a clipped edge, or a changed section blend causes them. The new sectioned
route is the native menu default. The "clean" and "grouped" CLI graph styles
remain available for diagnostic comparison. Current user-visible names still
describe PSD section and folder order.

Group view geometry is now explicit (native GroupInfo): a centered local x axis,
top padding, horizontal rail, and reserved frame space. All 15 groups in the
production-size actual menu import had every measured canvas child center
inside its own saved native group dimensions. Groups start collapsed on import
to avoid overlaying every ancestor at once; open a group with Ctrl+E or its
context menu. Each opened scope retains its own readable layout. This is
display metadata only and its separate canary rendered exactly.

The actual launcher-to-bridge-to-Paste path retained the original Index 0
MediaOut, created 160 additional tools (161 total native inventory including
host Custom polynomials), and saved and rendered successfully. The
production-size image was SHA-identical with the stable baseline.