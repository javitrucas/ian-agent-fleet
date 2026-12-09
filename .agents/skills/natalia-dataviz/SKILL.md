---
name: natalia-dataviz
description: Editorial data visualization grammar for Natalia (Grafista) using Teatro de Luz Intimo tokens, adaptive light/dark theme harmony, smooth Bezier curves, ranked horizontal comparisons, and crisp SVG/PNG output.
---

# Natalia Data-Viz Craft (Teatro de Luz Íntimo)

Use this visual grammar whenever producing charts, comparisons, or financial/agenda summaries:

## 1. Visual Form Selection
- **Category Ranking (`horizontal_bar`)**: Default for expense breakdowns, category distributions, or time allocations (`>= 3` items). Eliminates clipped angled X-axis labels and aligns labels + values + percentage share in clean editorial rows.
- **Period Comparison (`bar`)**: Grouped rounded-top gradient columns for 2+ series across the same labels (e.g., `Este mes` vs `Media histórica`).
- **Temporal Trend (`line` / `area`)**: Smooth cubic Bezier splines with subtle vertical gradient area fade for daily/monthly progression.
- **Part-to-Whole (`donut`)**: Thin sculptural ring (`<= 6` slices) with thin gap dividers and live interactive center readout.
- **Structured Breakdown (`table`)**: Clean `tabular-nums` alignment with subtle proportion bars when precision lookup is primary.

## 2. Color & Light/Dark Harmony
- Primary Warm Studio Palette: Spotlight Amber `#E89B48`, Terracotta `#DF6C4F`, Burnished Gold `#E6BA73`, Sage `#63A389`, Slate Violet `#8B7EB8`, Stone `#788496`.
- Every interactive chart adapts cleanly to both `#100F14` Dark Stage and `#F7F4EE` Warm Alabaster Light mode without heavy nested card frames.
- Highlight the hovered datum smoothly by dimming non-hovered siblings rather than jarring color shifts.
