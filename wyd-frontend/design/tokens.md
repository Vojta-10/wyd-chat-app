# Design tokens

The values behind the approved screens, taken from the canvas on 2026-12-29. *Decided, not built:* they become CSS variables in the design system slice. Components use the names below, never a raw colour.

Contrast was calculated with the WCAG formula. The rules are 4.5:1 for text and 3:1 for controls and focus rings.

## Colours

| Token | Dark | Light | Used for |
|---|---|---|---|
| `bg` | `#0E1517` | `#FFFFFF` | the page |
| `surface` | `#172124` | `#F1F5F5` | post form, inputs, selected menu row |
| `soft` | `#2B3A3F` | `#E0E9E9` | secondary buttons, hover, active navbar item |
| `float` | `#1D292D` | `#FFFFFF` | navbar, menus, chat windows |
| `ink` | `#EFF4F4` | `#101B1E` | text; background of the main button, with `bg` as its text |
| `muted` | `#9AABAE` | `#526265` | usernames, times, hints |
| `heart` | `#FF8E8E` | `#C42B3A` | a like you gave |
| `bad` | `#FF9C9C` | `#B3202F` | errors, delete, block |
| `focus` | `#2FA58D` | `#24866F` | focus ring: 3 px, 2 px away from the element |
| `veil` | `rgba(8,13,14,.6)` | `rgba(16,27,30,.3)` | behind a dialog |
| `glass` | `rgba(29,41,45,.8)` | `rgba(255,255,255,.84)` | the new post dialog |
| `shadow` | `0 10px 34px rgba(0,0,0,.42)` | `0 8px 32px rgba(16,40,46,.18)` | anything floating |

- **Lowest text contrast:** `muted` on `soft` is 4.95 in dark and 5.16 in light; `heart` on `soft` in light is 4.53. Don't lighten any of these.
- **`focus` differs from the canvas in light.** The canvas uses `#2FA58D` in both themes, which only reaches 2.47 to 3.05 on the light backgrounds. `#24866F` reaches at least 3.61.

## Accent colours

A person's accent can be any `#RRGGBB`, or none (then a neutral grey). These are the suggestions in settings:

| Orange | Yellow | Green | Teal | Blue | Violet | Pink | Brick |
|---|---|---|---|---|---|---|---|
| `#FF7A59` | `#F7D046` | `#7ED67E` | `#5CE1C6` | `#6FB7FF` | `#C3B1FF` | `#FF9FD0` | `#A8323E` |

- The accent fills avatars, banners, lit windows and your own chat bubbles. It's never the colour of text or the only sign of a state.
- Text on the first seven is `#0E1517` (7.2 or better); on brick it's white (6.6).
- *Open, for the design system slice:* choosing the better of `#0E1517` and white isn't enough for every colour. For some mid-tones both stay below 4.5, down to 4.3. The accent can also be almost the same as the page background.

## Type

**Gabarito** for headings, **Figtree** for everything else. Numbers that change (likes, countdowns) use figures of equal width.

| Role | Font | Size / weight / line height |
|---|---|---|
| Page title | Gabarito | 40 / 800 / 1.1 (36 for a profile name) |
| Section title | Gabarito | 24 / 700 / 1.2 |
| Small title | Gabarito | 20 to 22 / 700 / 1.2 |
| Post text | Figtree | 17 / 400 / 1.5 |
| Interface text, buttons, labels | Figtree | 15 to 16 / 600 or 700 / 1.4 |
| Hints, times | Figtree | 14 / 400 / 1.35 |

- Nothing is smaller than 14 px. Inputs are at least 16 px, because Safari on iPhone zooms into smaller ones.
- *Planned:* the fonts come from our own server (`@fontsource-variable/gabarito` and `@fontsource-variable/figtree`, both OFL-1.1, 6.0.0 on 2026-12-29), so the CSP needs no exception for Google. Check that Czech letters come from the font and not from the fallback.

## Shape and space

| What | Value |
|---|---|
| Buttons, navbar, search field, avatars | fully round |
| Banner, dialogs, night scenes | 28 px |
| Post form, chat windows | 24 px |
| Menus, chat bubbles, list rows, pictures | 18 to 20 px (use one: 18) |
| Text inputs | 16 px |
| Menu items | 13 px |

- **Spacing steps:** 4, 6, 8, 10, 14, 18, 24, 32, 48 px.
- **Smallest target:** 44 × 44 px, also in the phone navbar.
- **Widths:** feed and settings column 620 px, chat windows 300 px, page 1120 px.
- **Breakpoints:** up to 640 px the phone layout with the navbar at the bottom. Some pages change earlier, when their own content needs it:

  | Page | Changes at |
  |---|---|
  | Login, register | the street moves above the form at 820 px |
  | Profile | one column at 760 px |
  | Settings | the menu becomes its own screen below 760 px; "How others see you" sits at the side from 1080 px |
  | Chats | lit windows closed below 1080 px, only one side panel at a time below 1000 px, chat list as tiles below 900 px |

## Motion

| What | Time | Curve |
|---|---|---|
| Hover, colour change | 0.12 to 0.18 s | `ease` |
| A menu or preview appears | 0.24 s | `ease-out` |
| A chat window opens | 0.28 s | `cubic-bezier(.3,0,.1,1)` |
| A chat window closes | 0.15 s | `ease-in` |
| Chat panels slide | 0.32 s | `cubic-bezier(.3,0,.1,1)` |
| The page makes room for chats | 0.36 s | `cubic-bezier(.3,0,.1,1)` |
| A window in the street switches on or off | 0.8 s, one every 1.4 s | `ease` |

With `prefers-reduced-motion` all of these change at once, and the street stands still.

## Night scenes

The same in both themes, because it's always night there.

| Part | Login street | Chats and problem pages |
|---|---|---|
| Sky, top to bottom | `#123841` → `#2F7473` | `#143C45` → `#2A6A6C` |
| Building | `#0B1F23`, `#102B31` | `#061216` |
| Dark window | `#1D3C43` | `#17303A` |
| Moon | `#F1F3DE` | `#F1F3DE` |
| Neutral warm window | `#FBE3A2` | `#FBE3A2` |
