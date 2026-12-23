# CG research · scrollytelling web
Open **offline.html** using desktop Chrome or Edge. No server, CDN, network, or install. This edition keeps 15 horizontally linked pages, native vertical scroll, and a pinned graphic in each page. Older versions are preserved elsewhere in this branch.

- Scroll vertically to read; figure focus follows the reading position.
- Arrow Up/Down: one sentence. Arrow Left/Right or the page-end button: previous/next page. Browser Back and Forward also traverse page history and restore the sentence. Space / PageDown: next sentence, or next page at the end.
- F: full screen. O: overview. P: presenter window with notes, next cue, and stopwatch. N: cues. E: evidence. T: hide/show article text. H: controls. L: plain/dotted canvas. Home/End: first/last page.
- Edit **slides.js** (15-page structure), **sentences.js** (sentence/graphic cues), **scenes.js** (graphics), **bridges.js** (connective copy), **style.css** (appearance), **app.js** (scroll and navigation), and **presenter.js** (optional presenter window).
- Run `python build.py` to regenerate **offline.html**. The public build contains short labels, not the private rehearsal script. When delivering privately the speaker's exact 127 sentences are injected without changing the visual logic.
- Chrome verifies only software and layouts; test the actual presentation display. Keep the Canva version as a backup.
