+++
type = "fix"
summary = "Web Security takes a plan's plain_page, and its bar counts how many checks are held"
+++

The tls_only page check allows a server to draw a page over plain HTTP by a network name where the plan says why ("plain_page": "<why>"), such as a page that helps a device trust the server's certificate before it can be asked over HTTPS.
A check tool's bar now says how many of its requirements are met where one isn't ("112/113 web security checks held"), never the bare label above a line naming one that isn't.
