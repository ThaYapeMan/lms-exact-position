# Rules for changes

- Keep the plugin read-only. Add no commands, settings, notifications, retained data, or periodic work.
- Write plain LMS-style code. Tests per LMS version carry the proof.
- Change the query contract only with a new format version.
- Read LMS source to verify behavior. Write plugin code independently and copy no LMS code.
- Use English in documentation, comments and commit messages.
- Keep audio, private fixtures, logs and other test output out of Git.

The versioned ZIP in `dist/` is the release archive and belongs in Git.

## Style

- Use `strict` without `warnings`. Indent Perl and XML with tabs.
- Use camelCase for variables and subroutines. Start private helper names with an underscore.
- Below the licence, describe the plugin, its query and each reply field. Use other comments to explain why.
- Call the parent initializer and read the version from `install.xml` through `Slim::Plugin::Base` at startup.

## Releasing a version

Update the version in `install.xml`, documentation and tests. Run
`python3 scripts/build_release.py` from the repository root to write the
versioned ZIP in `dist/` and refresh `repo.xml` with its checksum. Commit both
files with the version changes.
