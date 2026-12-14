+++
type = "feature"
summary = "Tagging a release moves and commits the version for you, and the release has a button"
+++

You no longer have to bump before a release. Each tag button on the Gates page's Version card (Alpha, Beta, RC, and the new Release) works out the next version from the change notes at that moment. Where the version files don't say it yet, it moves them and makes a "Version X.Y.Z" commit first, and the button says so before you press it ("commits Version 0.17.0 first"). The commit and the tag stay on your computer until you push. Once anything is unpushed, the push it gives is 'git push --follow-tags', which sends the commit and the tag together. Unpushed commits no longer grey the tag buttons out.

Release (`callboard tool release final`) makes the release tag itself (v0.17.0). On a project with its own release branch, you run it there once the release pull request is merged, and it makes no commit there. Once a beta or RC is tagged, later notes don't move the version silently: the card says when they suggest more.

The card now says where the release stands, for example "Next release: 0.17.0, 9 commits since v0.16.0", or "0.17.0 is in beta: v0.17.0-beta.2 is its newest tag". It no longer says "isn't released yet, so it's the next release: no bump needed". Bump is still there, under "Choose another version", for picking a different version yourself.
