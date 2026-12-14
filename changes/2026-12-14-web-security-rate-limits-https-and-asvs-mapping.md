+++
type = "feature"
summary = "Web Security checks rate limits, HTTPS and known CVEs, holds every check to its ASVS mapping, and watches for new ASVS releases"
+++

Three more OWASP ASVS 5.0 requirements are verified:
- calls_limited (2.4.1): one client asking one route over and over is answered 429. The shared routes door (Routes 5) now holds how often each client asks each route: 300 at once, then 30 more each second, unless the table's "limit" says otherwise.
- tls_only (12.2.1): a server reached over HTTPS answers plain HTTP with nothing, or only a redirect to HTTPS. A server that runs on plain HTTP alone says why in tests/pagechecks.json ("plain_http").
- components_current (15.2.1): no CVE the Dependencies block found is left past the time callboard.toml's [upkeep] gives to fix it. It reads the block's last look; a project with no Dependencies block has nothing for it to read.
Every web security check is now held to its mapping by shared code. Each check names the attacks it guards against, its CWEs, and the ASVS requirements it verifies, or says why none fits (asvs_none). Every check a shared test ships is mapped, or said not to be about security under [elsewhere]. A check that isn't is said as "every check mapped" in every project's Web Security until it is.
The Dependencies block watches OWASP ASVS like a dependency, and says when a new release is out. Its new requirements are then mapped by hand.
An answer from upstream that isn't a version (a release tagged "latest") no longer stops the Dependencies report: it's said of that one dependency, and the rest are looked at as ever.
The shared tests move to Routes 5 and Page checks 38. Projects pick them up with `callboard tool shared sync`.
