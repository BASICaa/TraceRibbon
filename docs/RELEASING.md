# From issue to preview

Keep main ready to test. Use gh-pages only for the public demo. Branch from current main with one short-lived branch per change, such as feature/rust-support, fix/map-refresh, design/navigation, refactor/parsers, docs/setup or experiment/layout. Codex uses codex/ followed by the topic. Urgent fixes use the same review path.

Open a draft PR early. Link an issue, add evidence and resolve review threads. Run the Windows checks against the current base, review the final diff and squash merge. A solo maintainer can merge after self-review. Delete the topic branch once merged. Revert with a new PR if a regression escapes review.

## Preview checklist

1. Check the command version in flowpilot_core/bundle.py and the matching changelog entry. Use a new version for a new build. Patch for fixes, minor for features, major for incompatible changes.
2. Run the Windows suite, the studio browser test and the disposable host check described in the README. Check both installations and removals. Record any simulated behavior or missing manual evidence in the release notes.
3. For an accepted main commit, run the Preview workflow with its exact version tag, for example `v0.8.7-preview.1`. Inspect the draft, compare the ZIP with its SHA256 and confirm the commit before publishing as a prerelease. Never move a published tag.
4. Keep fresh Windows profile testing and independent offline reading on a second machine as stable release gates. If a preview is defective, flag it in the notes, direct users to the previous verified version and ship a corrected patch.
