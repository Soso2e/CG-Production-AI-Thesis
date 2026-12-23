# Graduation defense · cinematic deck

Open **offline.html** in desktop Chrome or Edge. No server, CDN, installation, or network access is required. The first version remains in the parent directory.

| Key | Action |
|---|---|
| Up / Down | Previous / next reveal within the current slide |
| Left / Right | Previous / next slide |
| Space / Shift+Space, Page Down / Page Up | Next / previous reveal or slide |
| F | Full screen |
| O | Slide overview |
| N | Rehearsal cues (appears over the slide, so avoid while projecting) |
| P | Open a separate presenter window with script, next cue and 15-minute stopwatch (before full screen) |
| E | Research facts and caveats, for Q&A |
| H | Show or hide the on-screen controls |
| L | Switch between dark and bright projection backgrounds |
| Home / End | First / last slide |
| Escape | Close the overview or cues / leave full screen |

## Edit or rebuild

- **slides.js**: 15 slide entries, including titles and speaker cues for each reveal.
- **scenes.js**: visible headlines, short evidence captions and custom diagrams. SVG in this file is authored illustration rather than an experimental mesh or a screenshot.
- **presenter.js**: optional second-window presenter view.
- **app.js**: keyboard and touch control, fullscreen, and navigation state.
- **style.css**: visual design, responsive layout, and reduced-motion behavior.
- **index.html**: source entry point. Rebuild the portable version with `python build.py`.

Do not commit private notes, unpublished imagery, or recordings to this public repository. The original Canva deck remains a backup. Test the presentation on the target display before presenting.

Refs #1.
