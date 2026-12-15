---
name: web-accessibility
description: Ensure interactive single-page web apps meet WCAG 2.1 AA accessibility standards (keyboard navigation, ARIA live regions, contrast, focus management, and semantic HTML).
---

# Web Accessibility (WCAG AA) Skill

Apply these accessibility standards whenever building or auditing interactive web UI in `index.html`:

## Semantic Structure
1. Use proper landmarks (`<header>`, `<main>`, `<nav>`, `<section>`) and a single `<h1>` with logical heading hierarchy (`h1` → `h2` → `h3`).
2. Use native interactive elements (`<button>`, `<input>`, `<select>`, `<a>`) instead of clickable `<div>` or `<span>` elements.
3. Associate every `<input>` and `<select>` with an explicit `<label for="...">` (or `aria-label`).

## Keyboard & Focus Polish
1. Every interactive control must be reachable via `Tab` / `Shift+Tab` and operable with `Enter` / `Space` (and arrow keys for sliders/tabs).
2. Define a clear, high-contrast `:focus-visible` outline (`2px solid` with `2px` offset) — never set `outline: none` without a visible replacement.

## Contrast & Live State
1. Maintain at least **4.5:1** contrast for normal text and **3:1** for large text and UI borders/controls.
2. Announce dynamic updates (timers, calculated values, status badges) using `aria-live="polite"` on the readout container.
3. Respect `prefers-reduced-motion: reduce` for animations and transitions.

## Browser Verification
When browser tools are available, verify zero console errors, check that all controls have accessible names, and confirm focus states remain clearly visible at both desktop and mobile viewports.
