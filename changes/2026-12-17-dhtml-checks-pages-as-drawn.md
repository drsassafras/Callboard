+++
type = "feature"
summary = "DHTML can check each page's HTML as the browser draws it"
+++

A new DHTML standard, Pages checked as drawn ([dhtml] html_as_drawn), has html-validate read each page the accessibility check draws, as Chromium has it once the page's script has run. It reads the plan's pages, or each .html file when there's no plan. Each finding names its element and the pages it's on. A page that draws itself from its script is mostly HTML that no file holds, and until now only its file was read. Rules about how markup is written (the doctype's case, how a boolean attribute is written, quotes) and a style a script sets are left to the file: the browser's own writing of the page can't say them.
Callboard checks its own dev UI this way, and with axe-core. Its page plan (tests/webplan.py) draws every page the page checks open, in the light look and the dark.
