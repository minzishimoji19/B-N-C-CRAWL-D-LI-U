# CGV3D Design System Specification

## Direction

The approved direction is Cinematic × Futuristic: premium dark surfaces, restrained CGV-inspired red, glass-like panels, high-contrast typography and immersive but legible 3D context.

## Proposed tokens

These are proposed implementation values, not current repository facts.

```css
:root {
  --cgv-bg: #08090c;
  --cgv-surface-1: #12141a;
  --cgv-surface-2: #1b1f27;
  --cgv-surface-glass: rgba(24, 27, 34, .78);
  --cgv-border: #2a2f3b;
  --cgv-border-strong: #454d5c;
  --cgv-red: #e50914;
  --cgv-red-hover: #ff2e3b;
  --cgv-red-deep: #9e0710;
  --cgv-text: #f7f7f8;
  --cgv-text-muted: #a4acba;
  --cgv-text-subtle: #6f7785;
  --cgv-success: #3ac26b;
  --cgv-warning: #d7a344;
  --cgv-danger: #ff5a62;
  --cgv-focus: #ff6570;
  --cgv-radius-sm: 6px;
  --cgv-radius-md: 10px;
  --cgv-radius-lg: 16px;
  --cgv-space-1: 4px;
  --cgv-space-2: 8px;
  --cgv-space-3: 12px;
  --cgv-space-4: 16px;
  --cgv-space-5: 24px;
  --cgv-space-6: 32px;
  --cgv-space-7: 48px;
  --cgv-shadow-panel: 0 16px 48px rgba(0,0,0,.32);
  --cgv-duration-fast: 140ms;
  --cgv-duration-normal: 220ms;
  --cgv-duration-slow: 420ms;
}
```

Typography recommendation: Inter for interface text and a restrained display face only for hero headings. Use 12/14/16/20/28/40/56px scale, 400/500/600/700 weights, and do not rely on a display font for form labels or critical instructions.

Breakpoints: 360px compact mobile, 640px mobile/large mobile, 900px tablet, 1200px desktop, 1440px wide desktop. Prefer container queries for cards where practical. Z-index layers: base 0, scene overlay 10, toolbar 20, drawer 30, modal 40, toast 50, focus/debug 60.

## Accessibility rules

- Minimum body contrast 4.5:1; red is not the only selected-state signal.
- All controls have visible keyboard focus.
- Seat state uses label, outline/glow and text summary, not color alone.
- Respect `prefers-reduced-motion` and provide a 2D route when WebGL is unavailable.
- Hero imagery must have meaningful alt text or be decorative explicitly.

## Visual rules

Use red for primary action and selected emphasis, not every link. Use glass surfaces only where content remains readable. Use gradients and glow as atmosphere, never as a replacement for borders or focus indicators. Keep the assistance disclaimer persistent near irreversible-looking actions.
