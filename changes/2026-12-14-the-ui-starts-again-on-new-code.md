+++
type = "feature"
summary = "The callboard UI starts again on its new code by itself once nothing it started is running"
+++

When callboard's own code changes under a running callboard UI, the UI starts itself again on the new code, on the same address and with the same keys, once nothing started from it is still running. An open page says once that callboard was updated and reloads on the new version when the server on the new code answers (not while a field is in use). The pages a restart had running are looked after by the new server as they were.
