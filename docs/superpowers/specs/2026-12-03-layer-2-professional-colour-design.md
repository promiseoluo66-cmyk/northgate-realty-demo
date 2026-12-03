# Layer 2 Professional Colour Editing — Design

## Goal

Add a deeper colour-correction layer while preserving the editor's existing project schema, operation registry, renderer and undo history.

## User-facing controls

1. **Curves:** four channels (master, red, green, blue). A curve is a space-separated sequence of normalized `x/y` points, for example `0/0 0.5/0.7 1/1`. Each channel accepts 2–8 points, starts at x=0, ends at x=1, and has strictly increasing x coordinates.
2. **Vibrance:** one intensity value from -2 to +2. It remains distinct from global saturation.
3. **Three-way colour balance:** existing red/green/blue controls for shadows, midtones and highlights remain available, with the existing preserve-lightness toggle.
4. **Colour ranges:** select one of red, yellow, green, cyan, blue or magenta, then adjust hue (-180..180 degrees), saturation (-1..1), and intensity (-1..1). This uses FFmpeg's `huesaturation` filter and must not be represented as a full HSL editor.

## Data and renderer mapping

| Canonical effect | MLT/FFmpeg filter | Parameters |
|---|---|---|
| `curves` | `avfilter.curves` | `master`, `red`, `green`, `blue` |
| `vibrance` | `avfilter.vibrance` | `intensity` |
| `hsl_range` | `avfilter.huesaturation` | `colors`, `hue`, `saturation`, `intensity` |

The range selector maps to FFmpeg colour flags: red `r`, yellow `y`, green `g`, cyan `c`, blue `b`, magenta `m`.

## Architecture constraints

- Effects are stored on the clip in the existing ordered `effects` array.
- All effects use the existing `effect.add`, `effect.set_enabled`, `effect.remove`, undo and redo flow.
- The tool registry, project validator, project executor and MLT renderer each enforce the allowlist and bounds.
- Invalid curve text must not reach MLT.
- Filter unavailability must fail rendering clearly, not silently omit the effect.
- Existing Layer 1 colour controls and non-colour effects must remain unaffected by colour reset.

## Acceptance

**Verified:** GitHub Actions run [#624](https://github.com/promiseoluo66-cmyk/northgate-realty-demo/actions/runs/47132600444) passed 524 Python tests, 137 Node tests and the D1 migration check, including real rendered-pixel identity/change assertions for Layer 2 filters.


- Valid contracts accepted; malformed curves and out-of-range values rejected.
- Project validation and executor enforce the same constraints.
- Render plan contains the expected filters in user-defined effect order.
- Neutral curves/vibrance/range settings preserve decoded pixels within codec tolerance.
- Non-neutral curves, vibrance and colour-range adjustments measurably change decoded pixels.
- Studio controls are unique, wired and covered by Node tests.
- Full CI passes before Layer 2 is marked complete.
