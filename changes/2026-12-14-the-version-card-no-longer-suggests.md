+++
type = "fix"
summary = "The Version card no longer suggests bumping again a version that isn't released yet"
+++

Right after a bump (committed or not), the version file says a version that isn't released yet. That's the release to make, but the Gates page's Version card starred the next minor as if it needed another bump. Now no step is starred while the version is the next release and the change notes since the last release agree with it, and the card says what's next instead: commit the version files where the bump isn't committed, then tag it. `callboard tool release bump` with no step refuses in the same case and says to name a step to move on all the same. Once that version is released, the next bump is suggested again as before.
