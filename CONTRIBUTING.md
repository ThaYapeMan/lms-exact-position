# Rules for changes

- Keep the plugin read-only. Add no commands, settings, notifications, retained data, or periodic work.
- Write plain LMS-style code. Tests per LMS version carry the proof.
- Change the query contract only with a new format version.
- Read LMS source to verify behavior. Write plugin code independently and copy no LMS code.
- Use English in documentation, comments and commit messages.
- Keep audio, private fixtures, logs and other test output out of Git.

The versioned ZIP in `dist/` is the release archive and belongs in Git.

## Releasing a version

Update the version in the plugin, its metadata, documentation and tests. Run
`python3 scripts/build_release.py` from the repository root to write the
versioned ZIP in `dist/` and refresh `repo.xml` with its checksum. Commit both
files with the version changes.
