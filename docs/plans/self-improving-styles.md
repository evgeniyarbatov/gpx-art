# Plan: styles that improve themselves

Status: planned on 2026-12-31. Nothing here runs on its own yet.

## Goal

Agents look at the kept styles from new perspectives, try one improvement at a time, and open a pull request only when the result beats the published version. The owner's only step is to merge or close it. There are no manual comparison sessions.

## Where taste comes from

This repo's git history. Since October 2025 about 145 styles have been tried and 26 are kept, so most of the decisions are already recorded:

| Evidence | What it says |
|---|---|
| A commit that cuts styles | The removed styles lost to the ones that stayed beside them that day |
| A style that survives many cuts | A strong yes |
| A style cut, then brought back | Not a clear no; left out of the evidence |
| Reworks of a kept style | What was worth improving, and in which direction |
| Commit messages, [taste.yaml](../../taste.yaml) and the [style catalog](../learnings/style-catalog.md) | The reasons |
| Merged and closed agent pull requests | New decisions, added as they happen |

Old versions of the code still run, so both sides of each past choice can be drawn again on the same track.

## The loop

1. **Choose** the kept style tried least so far, and the next perspective.
2. **Think.** The agent looks at the current renders, names the weakest thing, considers three ideas and tries one. It reads past experiments first, so it does not repeat a failure.
3. **Draw** before and after with the same seed, on a curvy mountain course and on made-up city blocks.
4. **Check.** Tests pass, only the allowed files changed, and every other style is pixel-identical.
5. **Judge.** A separate agent compares the two versions without knowing which is new, guided by the choices in the history. It judges more than once with the sides swapped; an unclear result counts as a loss.
6. **Propose.** A win becomes a pull request with the before and after pictures. A loss is written down with its reason.

## Perspectives

| Perspective | Question |
|---|---|
| Calligrapher | Where did the brush press, breathe and lift? |
| Printmaker | Which marks could no real tool have made? |
| Viewer across the room | Is there one clear shape and a quiet place? |
| Runner | Can you feel where the body worked, slowed and turned? |
| Remover | What can be taken away? |
| Sceptic | What is the best argument for cutting this style? |
| Neighbour | Which kept style solves this weakness better, and by what principle? |

## Limits

- Only the lat/lon styles in `scripts/gpx-art.py` at first.
- Tune kept styles; never add, rename or revive one. [Choose before inventing](../artistic-direction.md#choose-before-inventing) still applies, with the judge in place of the hand comparison.
- One style per pull request, and at most three waiting. Nothing reaches `main` without the owner.
- Agents run in a sandbox without access to GitHub or personal tracks.

## Steps

1. **Test the judge on the past.** Show it pairs from cuts it has not been told about. It must pick the kept style clearly more often than chance; if it cannot, stop here and rethink the judge.
2. **One supervised run** on one style, from idea to pull request.
3. **Five more runs**, started by hand. Continue if most of the pull requests are worth merging.
4. **Run on a schedule**, one experiment a night.
5. **Widen** to the elevation, time and series styles.

## Known risks

- Keeping or cutting a style is a choice between ideas. It says less about small refinements of one idea, so the judge may be weaker there.
- Some cuts were about duplicates, not looks. A single picture cannot show that.
- A judge can drift towards polish. [What fails](../artistic-direction.md#what-fails-avoid-or-rework) stays the final word, and closed pull requests correct it.
