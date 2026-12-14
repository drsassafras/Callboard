+++
type = "feature"
summary = "Web Security has 18 new checks, and verifies 23 more OWASP ASVS 5.0 requirements"
+++

Web Security now checks 18 more things, so more of each attack's OWASP ASVS 5.0 area is verified. Injected scripts goes from 10 of 15 requirements to 13 of 15.
Seven read the app's code, and each lets a file through only where tests/secureheaders.json declares it with why:
- json_by_encoder (hand_built): JSON is made by its encoder, never by joining strings.
- queries_parameterized (queries): database queries take their values beside them.
- templates_fixed (templates): no template is made from joined text.
- xml_safe (xml): no XML parser is told to resolve external entities or use the network.
- regex_linear (regexes): no Python or JavaScript pattern repeats a repeat in a way that can run for ever.
- debug_off (debug): no debug mode is left on.
- messages_checked (messages): a page's listener for other windows' messages reads the sender's origin.
Eleven are tried by the page checks:
- no_script_urls: no link, form, frame or button points at a javascript: address.
- no_clobbering: no element's name stands in for a property of the document or of its form.
- storage_holds_no_secrets: the browser's storage holds no password, cookie, signed token or secret.
- source_not_served: no server hands out .git, .env or the project's own code and settings files.
- no_listings: no folder lists its files.
- no_dev_endpoints: no docs, debug or monitoring page is left open. One that's meant is declared under "exposed" in tests/pagechecks.json.
- no_jsonp: JSON is never sent as script with ?callback=.
- scripts_same_signed_out: a script is the same with the session and without.
- session_unguessable: a session holds 128 bits at least, and one changed by a character is refused.
- no_default_accounts: admin/admin and the like are refused.
- repeats_refused: a field sent twice is refused at the door.
Four existing checks now also count the requirements they already proved: foreign_refused and foreign_routes_refused (3.5.2), session_renewed (7.2.2) and undeclared_refused (15.3.3).
The shared tests move to Secure headers 20 and Page checks 37. Projects pick them up with `callboard tool shared sync`.
