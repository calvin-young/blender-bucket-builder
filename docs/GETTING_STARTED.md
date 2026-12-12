# Getting started

For people who pack builds in Materialise Magics or Autodesk Netfabb and are new to Blender. Your first
bucket in five steps, about ten minutes. The [user guide](../bucket_builder/README.md) has the details.

## Install

1. Install [Blender](https://www.blender.org/download/) 5.2 (4.2 or newer should work; 5.2 is what is
   tested).
2. Download the newest Bucket Builder zip from the
   [releases](https://github.com/calvin-young/blender-bucket-builder/releases).
3. In Blender: **Edit > Preferences > Get Extensions**, the arrow at the top right, **Install from Disk**,
   pick the zip.
4. For 3MF files, install the 3MF Import/Export add-on the same way
   ([blender-3mf-io](https://github.com/calvin-young/blender-3mf-io)).

Blender in ten seconds: middle mouse turns the view, Shift + middle mouse pans, the wheel zooms. **N**
shows or hides the sidebar on the right, where the add-on lives in two tabs: **Bucket Packer** (packing)
and **Bucket Monitor** (the build check). **Ctrl+Z** undoes anything, packing included. 1 Blender unit
is 1 mm. Pick your printer under Bucket Monitor > Build Volume.

## 1. Import and lay out the parts

**File > Import** (STL or 3MF). Imported parts often land on top of each other: select them (**A** selects
all) and click **Lay Out Beside Bucket** in Bucket Packer > Manual Packing. Tick **Lay Out Imported
Parts** to have every later import laid out by itself.

![Parts laid out beside the bucket](images/getting-started/1_layout.png)

## 2. Rules and quantities

Bucket Packer > Autopacking > **Parts** lists every part once, with its copies. Click a row to set, for
every copy of that part:

* **Pack Rotation**: *Fixed* (keep the orientation), *About Z*, *Free* (any of 24 axis-aligned turns) or
  *Tilt Range*.
* **Quantity**: the *Copies* there are, *At Least* a number (copies are added), or *Fill* (as many as fit).
* **Must Fit First**: placed before everything else.

Below the list: **Spacing** (between parts, to the walls, in mm), **Rotation** (the default for every
part), **Strategy** (Priority, Part Quality, Max Density, Search Time). The preset button in the
Autopacking header saves these as a named preset; *Print Quality First*, *Fewest Buckets* and *Quick
Check* come with the add-on.

![Rules and quantities: the part list and the settings under it](images/getting-started/2_rules.png)

## 3. Pack

The line above the Pack button estimates how tall the build will be at least. Click **Pack ... From
Scratch**. Packing runs in the background: parts move as better layouts are found, and **Stop and Keep
Best** (or Esc) ends it at any time. Parts that don't fit go into a new bucket (After Packing > Overflow
Into New Buckets) or wait beside the bucket. **Last Result** gives parts packed, buckets, build height,
density and time. **Improve** gives the layout more time; **Lock Packed** keeps what is packed in place
so the next Pack only places new parts.

![After packing: the Last Result table](images/getting-started/3_packed.png)

## 4. Check

The badge in the viewport and the **Bucket Monitor** tab check the build live while you move parts by
hand (**G** moves, **R** rotates): collisions, parts closer than the spacing, parts outside the volume,
and meshes that are not clean solids. **Build OK** in green means nothing is wrong. Click a problem in
the list to go to it.

![The build check: Build OK](images/getting-started/4_check.png)

## 5. Export

Select the parts in the bucket (others may wait beside it), then **File > Export > 3D Manufacturing
Format (.3mf)** (the 3MF add-on). In the export options set **Export As: A Print File** and tick
**Selection Only**: a print file keeps every part where it sits. The add-on's default centers the parts
on the origin, as an FDM slicer wants, which would move your build. Then open the 3MF in your printer's
software as usual. (Checked by re-importing: same parts, same places, Build OK.)

## If something looks wrong

* A part is red: it collides with another. Orange: too close, or its mesh is not a closed solid (the row
  says how serious: *Likely fine*, *Unpredictable*, *May be rejected*).
* Packing is slow: Search Time *Quick*, or decimate heavy parts (Manual Packing warns about parts over
  1 M triangles).
* Report problems on [GitHub Issues](https://github.com/calvin-young/blender-bucket-builder/issues).
