# Verenta brand system

Verenta is the parent brand for three independent products by Dinesh Bolla. The name was chosen after a
web search found no software company or product using it; **no trademark, company-register or domain
check has been done**, and one is needed before commercial use.

| Product | Name | Accent (light / dark) | Repository |
|---|---|---|---|
| IT Service Intelligence | **Verenta Incident Insight** | `#1d5fc4` / `#6ea8ff` | it-service-intelligence-platform |
| AI Ticket Classification | **Verenta Ticket Triage** | `#6d3fc0` / `#b394f5` | ai-powered-ticket-classification |
| Automated Data Quality | **Verenta Data Quality** | `#0b7a6a` / `#3fc7b0` | automated-data-quality-platform |

## Rules
- **One accent per product.** Accents are for interactive elements and the active state only, never for
  chart series or status. Status colours (ok / warn / danger) are shared and always come with a text label.
- **Neutrals and type are shared.** Ink `#0e2a3d` is the brand colour; the logo tile is always ink.
- **Type:** the system UI stack (Inter where installed). No web-font download, so pages load fast and work
  offline. Scale: 15 px body, 1.6 rem page titles, tabular numbers for figures.
- **Mark:** a "V" in a rounded ink square; the right stroke takes the product accent. Files:
  `verenta-mark.svg`, `incident-insight-mark.svg`, `ticket-triage-mark.svg`, `data-quality-mark.svg`.
  Always pair the mark with the product name in text; never use the mark alone as a button.
- **Light and dark** are both designed, from the same tokens (`tokens.css`); dark mode follows the OS.
- **Voice:** plain, specific, no superlatives. Never show figures that were not computed from real data.
  Every product page states its readiness stage.

## Distribution
Each product copies `tokens.css` and its mark into its own repository (no shared runtime dependency), so
products stay independently deployable. Update the version comment in `tokens.css` when tokens change.
