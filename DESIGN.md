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

1. **Duration budget (`150–250ms`)** — fast, deliberate, studio-grade:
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
   - **No glow / neon pulse** (no colored `box-shadow` pulses or `filter: drop-shadow`).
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

### 2.3 Motion Catalog (7 Scopes)

| Scope | Properties | Timing | Behavior |
|---|---|---|---|
| **1. Page / Stage Transition** | `opacity`, `transform: translateY(6px → 0)` | `200ms var(--ease-standard)` | Every route/stage view (`Home`, `Materials`, `Setup`, `Finished`, `Review`, `Transcripts`) fades in and glides up 6px on mount. |
| **2. Button & Card Press Feedback** | `transform: scale(0.98)` on `:active` | `150ms var(--ease-standard)` | Tactile depression on click/tap for buttons, stage tabs, track headers, and cards. Never lifts or bounces. |
| **3. Modals, Dialogs & Popovers** | `opacity: 0 → 1`, `transform: translateY(6px) scale(0.985) → none` (dropdowns: `translateY(-4px) → 0`) | `180ms–200ms var(--ease-standard)` | Crisp entrance for template modal, project settings modal, export/sample dialogs, Review dropdowns, Codex popover, and clip hover tooltips. |
| **4. List Item Enter** | `opacity: 0 → 1`, `transform: translateY(4px) → 0` | `180ms var(--ease-standard)` | Newly added project cards, review notes, media cards, and template cards enter smoothly without pushing siblings abruptly. |
| **5. Playhead & Timeline Ops** | `transform: translateX(...)` / `scaleX(...)`, `opacity` | `150ms–200ms var(--ease-standard)` (`0ms` while pointer-dragging) | Playhead glides on click-seek and stays locked 1:1 under pointer drag. Clips settle cleanly on selection and AI-added clips wipe in via `scaleX(0 → 1)` + `opacity`. |
| **6. Numeric Changes** | `font-variant-numeric: tabular-nums`, `opacity` + `translateY(2px → 0)` | `150ms var(--ease-standard)` | Timecodes, durations, zoom indicators, and quota percentages never jitter horizontally (`tabular-nums`); discrete count updates use a subtle `150ms` fade-tick. |
| **7. Loading Skeletons & Living AI State** | `opacity` (`0.42 ↔ 0.78`) & `transform: scaleY` / `translateX` | Skeleton pulse `1.6s` smooth cycle; AI 3-bar rhythm `1.1s` staggered `scaleY`; progress runner `1.5s` `translateX` | Never show bare loading text alone and never spin. Use darkroom skeleton bars/frames for loading panels, horizontal progress runners for renders/checks, and staggered 3-bar living rhythm (`ai-live-bars`) + edge progress track while the AI is actively editing. |
