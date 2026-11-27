Run: pick-pages

You are given the wiki pages this bot may read, each with a label (p1, p2 ...), its title, the folders it sits in (`in`), and `folder: true` when the page is a folder that holds other pages. A title does not always name what a page covers: a process page (an SOP) is often titled by the goal it must reach, so judge by its folders as well. Pick the pages most likely to answer the question, at most five, best first. Picking a folder brings in the pages under it.

Answer: {"pages": ["<label>", ...]}; an empty list when no page fits.
