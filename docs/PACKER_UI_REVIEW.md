# Autopacking panel: review against what packing users expect

Written 2026-12-11 for the owner's goal: colleagues who pack in Materialise Magics or Autodesk Netfabb
should find the autopacker intuitive and complete. What those users expect comes from the two tools'
public documentation and interfaces as generally known (nothing measured here). Screenshots:
[before (1.12.0)](images/packer-ui/before-1.12.png), [after: parts](images/packer-ui/after-parts.png),
[after: results](images/packer-ui/after-results.png) (synthetic parts).

## What a Magics / Netfabb packing user expects

1. **A part table at the center**: every part with its quantity, its rotation freedom (none, about Z,
   free) and a "must place" / priority flag, editable per part, at a glance.
2. **Distances as plain numbers**: distance between parts, distance to the platform walls (and top /
   bottom), in mm.
3. **A strategy or profile**: packing algorithm / priority, packing time or quality level, max density.
4. **Profiles they can save and load**: the same settings every day, per printer or per customer.
5. **One clear Start**, then progress with an estimate, and a **Stop that keeps the best so far**.
6. **A results summary**: parts packed of total, build height, density, platforms used.
7. **Again / improve**: run more time on the result, or re-pack only the selection.
8. **Overflow into new platforms** when the job doesn't fit.
9. **Locking** parts in place, packing around them.

## What Bucket Builder had (1.12.0) and where it confused

Everything above existed in some form: the part list (copies, rotation, quantity, essential star),
clearances, Goal, Part Quality, Effort, Max Density, Overflow, Compare Layouts, Fix Issues, Improve,
Lock. The problems were presentation:

| Rank | Gap or confusing spot | Status |
| --- | --- | --- |
| 1 | One long panel with no order: buttons first, then Compare, the list, then 15 settings; the work flows the other way (what, rules, go, results) | **Fixed**: sub-panels Parts, Spacing, Rotation, Strategy, After Packing, Pack + result, then Compare / Fix Issues Options / Advanced closed |
| 2 | No results summary: one long sentence in gray at the bottom | **Fixed**: a Last Result table (parts packed, buckets, height, density, time, improvement over the first layout, what was left and what to do) |
| 3 | Part list unreadable in a normal sidebar ("De...", "C..." dropdowns) | **Fixed**: read-only Turn / Qty columns with titles, gray when inherited; the picked row edited in full below |
| 4 | No saved profiles | **Fixed**: Blender's preset popover in the panel header, every packing setting |
| 5 | Jargon: "Aim For", "Goal", "Effort", "Time (min)" | **Fixed** (labels only, identifiers kept): Preferred, Priority, Search Time, Minutes; Spacing in mm, Max Density in % |
| 6 | Lock only in a box for the active object | **Improved**: a Lock ... in Place toggle under the list |
| 7 | "Big Parts First" etc. needed their tooltips; no starter presets | **Fixed** (round 2): plain tooltips; Print Quality First, Fewest Buckets, Quick Check installed into the preset menu |
| 8 | No estimate before packing | **Fixed**: "At least N mm tall" / "At least N buckets" above Pack (a lower bound from part volume at Max Density) |
| 9 | No "lock everything packed" shortcut | **Fixed**: Lock Packed / Unlock All under the Pack buttons (then Pack places only the waiting parts) |
| 10 | Result didn't break down by bucket | **Fixed**: parts per bucket in the Buckets row (heights per bucket still open) |
| 11 | No "packed n of m" per part | **Fixed**: the Qty column shows n/m in red for parts not all packed |

Kept on purpose: the three actions Pack From Scratch / Improve (Keep Trying) / Fix Issues (the owner's
choice, 2026-11-19); Blender-native widgets only (sub-panels, UIList, preset popover).
