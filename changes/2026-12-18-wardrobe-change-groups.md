+++
type = "feature"
summary = "Wardrobe reviews looks that change together as one group with one Approve"
+++

Looks that depend on one another are now one change group on the review page, under "Changed together", with one Approve for all of them. Looks are linked when one defines a custom property another uses (a rule's `--x:` or a theme colour), when several start using variables that one approved rule defines, when a selector is written in another context (`.x` and `:root[data-mode="dark"] .x`, or under an `@media`), when a rule sits in a context whose own rule changed, when a gone rule's declarations reappear in a new rule, and when looks changed the same pictures. Each linked set is one group, so a look is in exactly one. The group's card holds its picture cards and the looks judged by their code, and its Approve stays off until each of its pictures has been on screen. The review refuses an approval of part of a group. The style guide still keeps each look on its own.
