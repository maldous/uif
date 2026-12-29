---
name: UIF Operations
colors:
  ink: "#152c32"
  porcelain: "#f3f6f7"
  teal: "#05685e"
  vermilion: "#b63722"
  primary: "#076a5d"
  focus: "#165dcb"
typography:
  body:
    fontFamily: "DM Sans"
    fontSize: "0.9rem"
    fontWeight: 400
  display:
    fontFamily: "DM Serif Display"
    fontWeight: 400
components:
  sign-in:
    backgroundColor: "{colors.primary}"
    textColor: "#ffffff"
---
# UIF Operations design

## Overview
Show scan age, release and coordinator state first. Link exceptions to evidence. Separate previews from actions.

## Colors
Use teal for selection and vermilion for exceptions. Pair status with text and shape. Keep focus visible in light, dark and forced colours.

## Typography
Use local DM Sans with tabular figures. Reserve DM Serif Display for the showcase. Retain font licences.

## Layout
Group navigation by task. Place delivery, projects and outcomes beside health, journal events and capacity. Use 24 px gaps, 24–56 px gutters and a 44 px row rhythm. Keep the mobile sign-in action above the fold.

## Components
Use local SVG icons. Expand rows for detail. Separate mobile menu and session controls. Restore focus on close and focus headings on navigation. Pair charts with tables. Mark gaps with a dash. Let operators set wallboard density and rotation.

## Public showcase
Set guest body text to 1rem. Support touch and keyboard. Label snapshots and replay beside observations. Render React directly. Exclude private evidence and overlays.

See the [full brief](docs/operations/design.md#interface-brief).
