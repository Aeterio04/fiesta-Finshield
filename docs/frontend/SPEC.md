## 1. Product
FinShield is privacy-preserving fraud intelligence for a consortium of 4 simulated banks (A, B, C, D), using the synthetic IBM AML HI-Small dataset.
- **Instant:** each payment is scored inside its bank (local XGBoost plus shared global MLP, event-time 1h/6h/24h counters).
- **Near real time:** banks send tokenised edges (M3) and high-risk flags (M4) through Gate 1 (bank egress) and Gate 2 (server ingress). The server builds a token graph and returns hints (M6) only for tokens that bank itself submitted and that 2 or more banks flagged.
- **Periodic:** federated retraining every 2 simulated days, promotion gates, registry, checksum-verified deployment, rollback.
- **Fusion:** each bank combines local, global and graph scores locally.

Message types: M1 global model, M2 model update, M3 token edges, M4 risk flag, M5 disabled, M6 hint.

## 2. People and their jobs
| Person | Question they open the app with | Frequency |
|---|---|---|
| Bank investigator | Which alert should I look at first, and why was it flagged? | All day |
| Consortium operator | Is collaboration working and is the current model safe? | Several times a day |
| Security operator | Did anything try to leave a bank that should not have? | On incident and daily |
| Evaluator or judge | Is this real, honest and better than working alone? | During a demo |

Design order of priority: investigator first, evaluator second (the demo), others third.

## 3. Roles and visibility (enforced by the API, never only by the UI)
| Page | Bank A-D investigator | Consortium operator | Security operator | Evaluator |
|---|---|---|---|---|
| Overview | own bank + global model | aggregate | aggregate + security | aggregate |
| Alerts and investigation | own bank only | counts only | counts only | counts only |
| Network | own submitted tokens + hints | full token graph | no access | aggregate pattern results |
| Models | own metrics + global | all | read lineage | all |
| Privacy and security | own events + modes | all | all | all, read only |
| Typology lab | own + global curves | all | no access | all |
| Live run | own lane | all lanes | all lanes | all lanes |

This is a demo role switcher, not authentication, and the UI says "Demo role".

## 4. Honesty and privacy rules (never break these)
1. Accounts and entities appear only as tokens. No raw IDs, exact cross-bank amounts or exact cross-bank timestamps in central views, API responses, URLs, logs or browser storage.
2. A bank role never receives another bank's alerts, features, tokens or edges. Hiding with CSS or React is a failure.
3. SHAP reasons explain the local XGBoost component only, and the label sits next to the chart.
4. Every PR-AUC appears with the positive prevalence of the set it was measured on.
5. Record-level epsilon (P2) and client-level epsilon (P1) are never merged, summed, ranked against each other or put on one axis. Show delta, accountant and privacy unit.
6. P3 is a secure-aggregation simulation and is always called a simulation.
7. Tokens are pseudonymous, never "anonymous".
8. Alerts support human investigation. They are not fraud verdicts.
9. Never invent a number, latency, score, reason or trend. Missing data reads "Not available" with a reason. Sample data is labelled "Sample data".
10. No claim of production readiness. No claim that cross-bank sharing is instant.

## 5. Design direction
### 5.1 Character
Calm, dense, exact. A tool used eight hours a day, closer to a well-made case-management product or CRM than to a "cyber security" dashboard. Confidence comes from alignment, typography and restraint.

Not allowed: dark neon, glows, gradients, glassmorphism, animated backgrounds, emoji, illustrations, 3D, world maps, gauge or speedometer charts, pie charts with more than 2 parts, giant hero numbers, a grid of identical stat cards, all-caps or letter-spaced labels, decorative icons on headings.

The one memorable element is **bank lanes**: four horizontal lanes (A-D) on a shared event axis. A bank role sees its own lane and three hatched, locked lanes, which makes the privacy model visible. Everything else stays quiet.

### 5.2 Colour tokens (CSS variables; no raw hex in components)
| Token | Value | Use |
|---|---|---|
| canvas | #F5F6F8 | app background, sidebar |
| surface | #FFFFFF | main content |
| surface-sunken | #EEF0F4 | wells, table header, hover |
| line | #E2E5EB | dividers |
| line-strong | #C9CED8 | control borders |
| ink | #161B26 | primary text |
| ink-muted | #525B6B | secondary text |
| ink-faint | #6B7382 | meta text on white only |
| accent | #2447D8 | primary action, selection, focus, links |
| accent-soft | #E9EDFC | selected row, active nav |
| risk-high / soft | #B42D25 / #FBEAE8 | high risk, blocked, failed |
| risk-medium / soft | #8F5300 / #FCF1DF | medium risk, held, warning |
| ok / soft | #176B43 / #E5F3EC | passed, verified |
| bank-a | #6741A5 | Bank A identity |
| bank-b | #0B7285 | Bank B identity |
| bank-c | #6B5B53 | Bank C identity |
| bank-d | #A03A72 | Bank D identity |

Rules: risk colours mean risk or failure only. Bank colours mean bank identity only and always appear with the bank letter. Low risk is neutral grey, not green. Colour is never the only signal. Body text meets 4.5:1 contrast; control borders and chart marks meet 3:1.

### 5.3 Type
IBM Plex Sans 400, 500, 600, self-hosted with @fontsource. IBM Plex Mono only for tokens, hashes, checksums and version strings. No CDN fonts.
| Style | Size / line height | Weight | Use |
|---|---|---|---|
| meta | 12/16 | 400 | timestamps, help text |
| table | 13/18 | 400 | cells, chips |
| body | 14/20 | 400 | default |
| section | 16/24 | 600 | section titles |
| page | 20/28 | 600 | page titles |
| figure | 28/32 | 600 | key figures |

All numbers use tabular figures and are right-aligned in tables. Sentence case everywhere. Prose lines stay under 75 characters.

### 5.4 Space, shape, depth
- 4px grid. Allowed gaps: 4, 8, 12, 16, 24, 32, 48.
- Radius: 6 for controls, 10 for panels and popovers, full only for status pills and avatars.
- Prefer 1px dividers to boxes. Do not put every block in a card; never put a card inside a card.
- Shadow only on popovers, menus, dialogs and drawers: 0 8px 24px rgba(22,27,38,0.12).
- Control height 32 (compact 28). Table row 36. Minimum hit area 32x32.

### 5.5 Layout
Sidebar 232 (collapsed 56) | main column (padding 24, readable maximum 1200) | optional context panel 340. Top bar 52. Designed at 1440x900, fully usable at 1280x720 (projector). Below 1200 the context panel becomes a drawer; below 1024 the sidebar collapses; 768 must not break.

```
+-----------+------------------------------------------+--------------+
| FinShield | Alerts / AL-0123   [Live] v12 [Demo role]|              |
| Overview  |------------------------------------------| Token        |
| Alerts  7 | Title and actions                        | details      |
| Network   | Section: score summary                   | ------------ |
| Models    | ---------------------------------------- | Versions     |
| Privacy   | Section: why      | Section: cross-bank  | ------------ |
| Typology  | ---------------------------------------- | Activity     |
| Live run  | Section: neighbourhood and timeline      |              |
+-----------+------------------------------------------+--------------+
```

### 5.6 Reference patterns to reproduce
1. **CRM record page:** left navigation with grouped saved views; centre column with a chart, a task-like list and an activity feed; right column with identity header, four figures and collapsible key-value groups.
2. **Comparison bar chart:** two stacked horizontal bars per category (solid = this item, pale = typical), dotted gridlines, dark tooltip with both exact values.
3. **Profile card:** identity, verification mark, short meta line, a row of figures, two actions. Use it for bank participants and tokens.
4. **Activity timeline panel:** an info banner on top, then events with a status glyph, title, time, a bordered key-value block and one full-width action.
5. **Checklist card:** completed and pending items with a progress line "4 of 6 complete". Use it for promotion gates.
6. **Settings panel:** segmented control on top, then rows with icon, label and a tinted value chip on the right. Use it for privacy modes.
7. **Schedule timeline:** rows per actor, shared time axis, compact blocks, a "now" line, dashed blocks for problems, and an anchored popover with details and two actions. Use it for bank lanes.

### 5.7 Motion
120ms for hover and press, 180ms for popovers and drawers, ease-out. Motion only explains a change the user caused or a live event arriving. No entrance animations on page load, no count-up numbers. Honour reduced motion.

### 5.8 Interface writing
| Write | Not |
|---|---|
| Blocked before leaving Bank B | Egress DLP violation |
| Also flagged at another bank | k-anonymity threshold satisfied |
| Run live cycle | Execute pipeline |
| Held: only 1 bank has reported this | k<2 |
| Not available. The E5 run has not produced results yet. | No data |

Buttons name the action, and the result uses the same verb. Errors say what failed and what to do. No apologies, no exclamation marks.

## 6. Stack
React, TypeScript strict, Vite, React Router, TanStack Query, Tailwind CSS driven by the tokens, Radix primitives (shadcn/ui only if fully restyled), Recharts, Cytoscape.js with cytoscape-fcose, lucide-react (16px, 1.5 stroke), Vitest, Testing Library, Playwright, axe. API: FastAPI in `backend/api/`; TypeScript types generated from OpenAPI. Current stable releases pinned exactly with a lockfile. No Redux, CSS-in-JS, second chart library or extra UI kit.

## 7. Boundaries
May edit: `frontend/`, `backend/api/`, `tests/api/`, `docs/frontend/`, dependency files and run scripts.
Must not edit: `ml/`, `shared/`, other `backend/` folders, existing artifacts. Report needed changes to their owner.

## 8. Definition of done for any page
1. Loading, empty, unavailable, error and success states all designed.
2. Works for every role allowed to see it; blocked cleanly for others.
3. Keyboard usable with visible focus.
4. Correct at 1440x900 and 1280x720.
5. No console errors or warnings.
6. Every number traceable to an API field.
7. Charts have a table view.
8. Screenshots taken, critiqued and fixed.
