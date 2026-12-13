+++
type = "feature"
summary = "Typed change notes: grouped release notes, commit messages and a suggested bump"
+++

Each change note now starts with a small header: its type (feature, fix, change, security or internal) and a one-line summary.
From the notes, 'callboard tool release notes' groups the release notes by type, 'callboard tool release message' writes the commit message, and the bump suggests patch, minor or major.
The Gates page lists the notes with their types, shows and copies the commit message, writes a note, and marks the suggested bump.
'callboard hook install' adds a commit-msg hook that fills in an empty message.
With [release] notes_from set, the release check also wants every commit since the last release to carry a note.
