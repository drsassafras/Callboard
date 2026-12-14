+++
type = "feature"
summary = "Web Security shows each check's browser support, and, for a picked attack, how strongly it's stopped and how much of OWASP ASVS 5.0 is verified"
+++

Each web security check now says whether the browser does it or the server does. A check the browser does has a tag, "Within targets" or (in amber) "Outside targets", that also shows the share of visitors worldwide it leaves uncovered because their browser can't do it. Its info names the versions it needs and which target browsers lack it. The data comes from MDN's browser data and caniuse's usage, the same data Browser targets reads.
Each check's info also names the OWASP ASVS 5.0 requirements it verifies.
Picking an attack in the "Guards against" filter shows one line above its checks:
- a rating. Stops it means the attack is shut in every target browser. Well covered means everything Callboard checks for it is on, but either it's too broad for checks to rule out or some target browsers lack part of it. Partly and Not guarded are the other two ratings.
- how much of the attack's ASVS 5.0 area the checks verify, by level, and how many requirements no Callboard check can verify. The info lists each requirement, verified or not.
- the share of visitors whose browsers aren't covered, and what to turn on next to strengthen it.
The line says these are estimates, not a guarantee, and recommends an independent security audit.
The mapping is kept in callboard/websecurity.toml: each check's browser and asvs, and each attack's layers, shuts and asvs. The ASVS requirements' words and levels are in callboard/websecurity-asvs.json, read from OWASP's ASVS 5.0.0 file.
