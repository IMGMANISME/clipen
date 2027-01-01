# Clipen Design & Motion System (`DESIGN.md`)

Unified Darkroom Editing-Desk design language for Clipen across **Web**, **macOS (SwiftUI / AppKit)**, and **Windows (WinUI 3)**.

---

## 1. Visual Foundations (Darkroom Editing Desk)

- **Surfaces**: `--bg: #11100F`, `--surface-0: #0C0B0A`, `--surface-1: #181715`, `--surface-2: #201E1B`, `--surface-3: #2A2723`
- **Borders**: `--line: #2E2B27`, `--line-strong: #4A4640`, `--line-input: #6F6A61` (flat 1px hairlines; no card-inside-card, no shadows, no backdrop blur, no decorative gradients)
- **Ink**: `--text: #F2EFE9`, `--text-2: #A8A29A`, `--disabled-text: #7D7870`
- **Accent**: `--accent: #E9B44C` (grease-pencil gold — reserved strictly for the single primary CTA per screen, active/selected border + tint, and timeline playhead)
- **Typography**: fixed readable baseline (`16px` body, `14px` auxiliary floor, `13px` timeline floor only), monospace + `tabular-nums` for timecodes, durations, and counters
- **Spacing & Radii**: 4px spacing grid (`4 / 8 / 12 / 16 / 24 / 32px`), `6px` controls/tags, `8px` cards/modals
- **Timeline Track Category Palette** (muted mineral darkroom tones, no rainbow):
  - Captions / Title cards: `#C89B4B`
  - Locations: `#6E95BF`
  - Transitions: `#B87A62`
  - Light FX: `#9883B0`
  - Stickers & Overlays: `#6B9A78`
  - Picture: `#7D7870`
  - Music: `#4E8A5E`

---

## 2. Motion System (Cross-Platform Spec)

### 2.1 Core Principles & Hard Rules

1. **Duration budget (`150–250ms`)** — fast, deliberate, studio-grade. Only what crosses a distance takes longer: a page, a card growing into its page, a shot sliding to its new place (`--motion-travel: 420ms`), and a whole picture pushed on to the next (`560–760ms`, eased in as well):
   - `--motion-fast: 150ms` — press feedback, micro-state, tooltips, numeric tick
   - `--motion-base: 200ms` — page transitions, dropdowns, modals, list item enter
   - `--motion-slow: 250ms` — large modal/dialog enter, timeline playhead seek settle
2. **Single easing curve across the entire product**:
   - `--ease-standard: cubic-bezier(0.22, 1, 0.36, 1)`
   - Smooth exponential deceleration into rest. Zero overshoot.
3. **Compositor-only properties**:
   - **ONLY animate `opacity` and `transform`** (`translate`, `scale`, `scaleX`, `scaleY`).
   - Never animate `width`, `height`, `top`, `left`, `margin`, `padding`, `border-radius`, or `box-shadow`.
4. **Strictly forbidden**:
   - **No bounce / spring overshoot** (no `cubic-bezier` with `y > 1`, no elastic keyframes).
   - **No rotation / spinning loaders** (no `rotate(360deg)` spinners; replace with progress runner or skeleton).
   - **No glow / neon pulse** (no colored `box-shadow` pulses or `filter: drop-shadow`), with one exception: the green light behind the picture **the AI is working on** (scope 8). It means that and nothing else, so nothing else may use it.
   - **Nothing plays twice**: footage and shots shown while the AI works each come once; when there is nothing new, the last picture stays. A loop is allowed only for a sign of life that carries no picture (the light, the drift, the running step).
5. **Reduced motion (`prefers-reduced-motion: reduce`)**:
   - Disable all `transform` movement and keyframe loops.
   - Keep instant state clarity (`animation: none`, `transition-duration: 0.01ms` or `opacity`-only instant swap).
   - On macOS: respect `NSWorkspace.shared.accessibilityDisplayShouldReduceMotion` / `@Environment(\.accessibilityReduceMotion)`.
   - On Windows: respect `UISettings.AnimationsEnabled`.

### 2.2 Cross-Platform Curve Mapping

| Platform | Easing Equivalent to `cubic-bezier(0.22, 1, 0.36, 1)` | Durations |
|---|---|---|
| **Web (CSS)** | `cubic-bezier(0.22, 1, 0.36, 1)` (`var(--ease-standard)`) | `150ms` / `200ms` / `250ms` |
| **macOS (SwiftUI)** | `.timingCurve(0.22, 1.0, 0.36, 1.0, duration: ...)` | `0.15` / `0.20` / `0.25` |
| **macOS (AppKit / CA)** | `CAMediaTimingFunction(controlPoints: 0.22, 1.0, 0.36, 1.0)` | `0.15` / `0.20` / `0.25` |
| **Windows (WinUI 3)** | `KeySpline(0.22, 1.0, 0.36, 1.0)` on `SplineDoubleKeyFrame` | `150ms` / `200ms` / `250ms` |

---

### 2.3 Motion Catalog (9 Scopes)

| Scope | Properties | Timing | Behavior |
|---|---|---|---|
| **1. Page / Stage Transition & Section Reveal** | `opacity`, `transform: translateY(8px → 0)` | `200ms var(--ease-standard)`, sections staggered by `45ms` (`0 / 45 / 90 / 130ms`) | Every route/stage view (`Home`, `Materials`, `Setup`, `Finished`, `Review`) reveals its primary structural regions in crisp top-to-bottom / left-to-right cadence without waiting longer than ~330ms total. |
| **2. Hover Lift, Crisp Border Brighten & Press Feedback** | `transform: translateY(-4px)` on card `:hover`, its film or clip playing once, (`-1px` on primary/secondary buttons), `border-color` brighten (`--accent` for interactive cards, `--line-strong` for items/buttons), `scale(0.98–0.99)` on `:active` | `150ms var(--ease-standard)` | Tactile darkroom elevation without glow, shadow, or gradient. Cards lift subtly with a crisp border highlight on pointer hover and settle cleanly on press (`0ms` bounce). |
| **3. Modals, Dialogs & Popovers** | `opacity: 0 → 1`, `transform: translateY(8px) scale(0.985) → none` (dropdowns: `translateY(-4px) → 0`) | `200ms–250ms var(--ease-standard)` | Crisp entrance for template modal, project settings modal, export/sample dialogs, Review dropdowns, Codex popover, and clip hover tooltips. |
| **4. List & Card Staggered Enter** | `opacity: 0 → 1`, `transform: translateY(8px) → 0` | `200ms var(--ease-standard)`, `32ms` stagger per item (capped at `224ms` from item 8+) | Project cards, media cards, template cards, aspect cards, review notes, and guide steps cascade in with a clean, restrained cadence. |
| **5. Playhead & Timeline Ops** | `transform: translateX(...)` / `scaleX(...)`, `opacity` | `150ms–200ms var(--ease-standard)` (`0ms` while pointer-dragging) | Playhead glides on click-seek and stays locked 1:1 under pointer drag. Clips settle cleanly on selection and AI-added clips wipe in via `scaleX(0 → 1)` + `opacity`. |
| **6. Numeric Roll-Up & Tabular Stability** | `font-variant-numeric: tabular-nums`, rAF ease-out quart count roll-up (`AnimatedNumber`) | `240ms` ease-out quart (instant final value under `prefers-reduced-motion: reduce`) | Key counters (film duration, caption/graphic counts, usable clip counts, review note badge, quota %) smoothly roll from `0` or prior value to target with zero horizontal jitter. |
| **7. Loading Skeletons & Living AI State** | `opacity` (`0.42 ↔ 0.78`) & `transform: scaleY` / `translateX` | Skeleton pulse `1.6s` smooth cycle; AI 3-bar rhythm `1.1s` staggered `scaleY`; progress runner `1.4s–1.5s` `translateX` | Never show bare loading text alone and never spin. Use darkroom skeleton bars/frames for loading panels, enclosed horizontal progress tracks for connecting/renders/checks, and staggered 3-bar living rhythm (`ai-live-bars`) + edge progress track while the AI is actively editing. |
| **8. The AI at Work** (`AiFloat`, `CutPass`, `WaitingFootage`) | `translate` (`4px ↔ 0`), `opacity` of the light | drift `6.4s`, light `3.2s`, a flare of `1.1s` for each thing the AI does | The picture the AI has its hands on lifts off the page with a green light behind it (`--ai-light`), at the size it has without it; the light falls on the panels round it. **The picture keeps one size from the first cut to the finished film**: the timeline has one fixed height meanwhile, however many lanes it gains, and gives the status line its room back at the end (`heldTimelineHeight`); a new picture takes over once it can be painted, never up from black. It follows the AI's real signs of life (`data-ai`): bright while it works, lower once it has thought for `90s`, still and lower again but plain to see after `8min` without a move, and gone the moment it is through, stopped, or no longer heard of. **A film that is changed has the same light all the while**, wherever the playhead is, and brighter while it is in what the AI changed. Before the first cut it holds the person's own footage, moving on only when the AI has done something; after that, the change just made or a shot not seen yet. |
| **9. Moving On** (`turnPage`, `startMotion`) | View Transitions; `transform`, `opacity` | `420ms`, leaving `140–180ms` | The bar on top stays still. Later steps come in from the right, earlier ones from the left; a project's card grows into its page and back. Lists close up around a card that left, a chosen frame slides to the next choice, a menu leaves instead of vanishing. The whole page never fades: that reads as a reload. |
