---
name: Repo Insights
description: Weeks of work drawn as rock layers, inside a slate survey-map shell
colors:
  slate: "#26313f"
  slate-muted: "#c3ced9"
  map-gold: "#e3b62c"
  ground: "#f3f6f8"
  strip: "#e0e7ed"
  surface: "#ffffff"
  ink: "#1d2733"
  ink-muted: "#526171"
  rule: "#cdd7df"
  axis: "#8d9baa"
  link: "#1f5fae"
  rock-purple: "#7a4f9e"
  rock-teal: "#1f9384"
  rock-orange: "#d9622b"
  rock-ochre: "#d3a413"
  rock-blue: "#3f78c4"
  rock-other: "#a9b5c0"
  added: "#0f9a86"
  deleted: "#dd6a35"
  state-waiting: "#ad3a12"
  state-unfinished: "#f1d06a"
  state-info: "#c9dcf3"
  state-quiet: "#dbe2e8"
typography:
  headline:
    fontFamily: "Public Sans, Segoe UI, system-ui, sans-serif"
    fontSize: "2rem"
    fontWeight: 750
    lineHeight: 1.15
    letterSpacing: "-0.02em"
  title:
    fontFamily: "Public Sans, Segoe UI, system-ui, sans-serif"
    fontSize: "1.3125rem"
    fontWeight: 700
    lineHeight: 1.25
    letterSpacing: "-0.01em"
  body:
    fontFamily: "Public Sans, Segoe UI, system-ui, sans-serif"
    fontSize: "1rem"
    fontWeight: 400
    lineHeight: 1.45
  label:
    fontFamily: "Public Sans, Segoe UI, system-ui, sans-serif"
    fontSize: "0.8125rem"
    fontWeight: 550
rounded:
  sm: "3px"
spacing:
  gutter-phone: "16px"
  gutter: "32px"
  column-gap: "40px"
  section-gap: "56px"
components:
  button:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    rounded: "{rounded.sm}"
    padding: "6px 12px"
    height: "38px"
  button-primary:
    backgroundColor: "{colors.map-gold}"
    textColor: "{colors.ink}"
    rounded: "{rounded.sm}"
    height: "48px"
  chip-waiting:
    backgroundColor: "{colors.state-waiting}"
    textColor: "{colors.surface}"
    rounded: "{rounded.sm}"
  readout:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    rounded: "{rounded.sm}"
    padding: "14px 16px"
---

# Design System: Repo Insights

## Overview

**Creative North Star: "The Survey Map"**

Work is drawn the way a geological survey draws ground: as layers whose size means something. The shell is a plain, familiar tool in slate and cool gray, and strong color belongs to the rock.

Headings state what the data says ("api and website took 95% of commits"). The line under a heading says how it was counted.

**Key Characteristics:**
- Slate top bar, pale strip of filters, open ground with no card grid
- Five rock hues in flat color, one per repo
- Conclusions as headings
- Light and dark, following the device

## Colors

Cool slate neutrals carry the tool; map colors carry the data. Dark mode has its own steps of every color, defined beside the light ones in `app/static/style.css`.

### Primary
- **Slate** (#26313f): the top bar and the sign-in page.
- **Map Gold** (#e3b62c, hover #f0c748): the current tab and the one main action on a page. Nothing else.
- **Shell Outline** (#71808f): buttons on the slate bar.

### Secondary
- **Rock Purple, Teal, Orange, Ochre, Blue**: the five repos with the most lines in the past year, in that order.
- **Rock Other** (#a9b5c0): every other repo.

### Tertiary
- **Added** (#0f9a86) and **Deleted** (#dd6a35): the weekly lines chart.
- **State colors**: new (#1f5fae with white text; #86b6ee with dark text in dark mode), waiting, unfinished, info (old issues and bot updates) and quiet (also in progress). Always with a word.

### Neutral
- **Ground** (#f3f6f8), **Strip** (#e0e7ed), **Surface** (#ffffff), **Ink** (#1d2733), **Muted Ink** (#526171), **Rule** (#cdd7df), **Axis** (#8d9baa).

### Named Rules
**The Rock Is the Repo Rule.** A repo keeps its hue whatever filter is set.
**The Two Cues Rule.** Color never identifies a repo alone; its name is in the legend and the readout.

## Typography

**Body Font:** Public Sans, self-hosted, with Segoe UI and system-ui as fallbacks. One family for everything.

### Hierarchy
- **Headline** (750, 2rem, 1.15; 1.625rem on phones): one per view.
- **Title** (700, 1.3125rem, 1.25): the conclusion that heads each section.
- **Body** (400, 1rem, 1.45): text up to 68ch.
- **Label** (550, 0.8125rem): filters, table heads, chips.
- **Supporting sizes:** .75rem and 12px for tags and chart labels, .875rem and .9375rem for tables and controls, 1.0625rem for readout titles, 1.1875rem for the brand.

Numbers in columns use tabular figures.

## Layout

A 12-column grid up to 1480px, with 40px between columns and 56px between sections. Attention takes seven columns and the rock layers five; charts pair as halves. Below 1100px everything is one column. Below 760px the filters fold into one summary line, tabs span the width, and the repo, contributor and file tables become lists of labeled values. Sections are separated by space and hairlines.

## Elevation & Depth

Flat. Depth comes from tone: slate, strip, ground, surface.

**Shadow Vocabulary**
- **Tooltip** (`0 6px 18px rgb(20 30 42 / .2)`): the chart tooltip and the repo list, the only floating elements.

## Shapes

Nearly square corners (3px; 5px on the app icon) on controls, chips and the readout, like the furniture on a printed map. Layers are flat, straight-edged blocks: no waves, no patterns.

## Components

### Buttons
Quiet and outlined: surface fill, 1px axis border, 38px high. Hover darkens the border, active fills with strip, disabled fades to 55%, focus shows a 2px outline. The gold primary button marks the one main action: signing in, adding a guest, choosing repos, downloading a recap.

### Chips
A state in one or two words on a solid state color. Not clickable.

### Inputs
Native selects with a label above, matching the buttons; 44px high on phones. Repo is a combobox: type to filter, arrows and Enter to choose.

### Navigation
Four text tabs in the slate bar, and a fifth, Guests, for the owner. The current one has white text and a 4px gold underline.

### Rock layers (signature)
Weeks stacked newest on top, or months when the range is longer than 53 weeks. Area is lines added, split across by repo. Quiet stretches are straight lines labeled with their length. Pointing at a layer fades the rest to 38% and fills the readout above; Newer and Older do the same from the keyboard. A table follows.

### Charts
Weekly charts and the calendar are one tab stop each. The selected period is outlined, and its commits open below with Newer, Older and Close.

### Set aside
A clock button opens its choices inline, never in a floating menu. Undo takes the place of what was set aside.

### Recap image
Always light, 1200px wide, with its own legend. Hidden private repos keep a color and lose their name.

## Do's and Don'ts

### Do:
- **Do** write the finding as the heading and the counting rule under it.
- **Do** give every chart a "View as table".
- **Do** validate new hues for color blindness in light and dark before using them.

### Don't:
- **Don't** use rock hues for buttons, states or decoration.
- **Don't** put sections in cards; the readout is the only boxed panel.
- **Don't** carry the geology into labels or navigation. A week is a week.
