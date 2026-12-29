---
name: tune-style
description: Improve one existing gpx-art style by rendering previews, looking at them, and judging them against the artistic direction. Use when asked to tune, fix or rework a style.
argument-hint: "<style> [what bothers you]"
---

1. Read only that style's function, the sections on what fails and on its family in `docs/artistic-direction.md`, and its line in `taste.yaml`. If the style is listed under `cut`, say why it was cut and stop.
2. Render the current version as a baseline, with a scratch folder outside the repo as `OUT`:

   ```bash
   echo '{"style":"<style>"}' > $OUT/p.json
   uv run python scripts/render.py --seed 7 --params $OUT/p.json --inputs samples/vmm-100-mile.gpx --out $OUT/before
   ```

   Ask for a second track with a different shape (boxy city streets against curvy trails). Without one, say the result is judged on one track only.
3. Look at the image. Name in one sentence what fails, using the terms in the direction. Agree on that with the user before changing code.
4. Change one thing, render with the same seed into `$OUT/after`, and compare both images. Prefer the shared helpers. Stop after four rounds, and keep previews: full size is slow and adds nothing here.
5. Show the user the before and after paths without saying which is which, and let them choose. "Neither" is an answer: then restore the old code.
6. If the new one wins, run `make test` and `make gallery`, and check that `git status` shows only this style's image changed. Update the direction only if the style's intent changed.

Never add a new style from here. The user's choice decides, not your own taste.

Arguments: $ARGUMENTS
