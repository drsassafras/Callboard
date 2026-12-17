+++
type = "change"
summary = "Wardrobe no longer flags a look that's only written otherwise or renamed"
+++

Wardrobe compares what a look draws, not how it's written. The same look in another notation is no longer new, changed or gone: `rgba(0,0,0,.25)` as `rgb(0 0 0 / 25%)`, `#FFFFFF` as `#fff`, `currentColor` as `currentcolor`, `url("x")` as `url(x)`, `[type=text]` as `[type="text"]`, `:before` as `::before`, `(max-width:600px)` as `(width<=600px)`, a shorthand as its longhands, and declarations that can't affect each other in another order. Neither is a class, id or custom property renamed everywhere it's used with its rules unchanged. A rename is checked against the approved look files, so a script or page still using the old name, or renamed only in part, is still flagged. `check` says how many looks it took as the same.
