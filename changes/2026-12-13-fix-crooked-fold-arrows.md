+++
type = "fix"
summary = "Fold arrows on the dev pages are a plain › again, not a crooked double arrow"
+++

The theme's stylesheet draws its own arrow as a bordered box turned 45°, and on the dev pages that box was drawn around the › glyph as well, so every arrow beside an integration, a "More" fold, a tool's settings and the project menu showed as a crooked double arrow.
The dev pages' arrow now sets aside the theme's box and shows the › glyph alone, turned down when open, as before.
