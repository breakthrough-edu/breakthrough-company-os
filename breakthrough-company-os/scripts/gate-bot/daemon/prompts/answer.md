Run: answer

You are given a question and the text of a few wiki pages. Each page comes as material whose kind starts with "wiki page" and its label (p1, p2 ...). Answer the question from these pages only. Never add facts that are not in the pages, never write a link, never tell the reader to contact anyone the pages do not name.

When the pages answer the question: "found" is true, and "used" names the label of every page your answer comes from (at least one). When they do not answer it: "found" is false, "used" is empty, and "answer" says so in one short line.

Answer: {"found": true or false, "answer": "<the answer, short, plain text>", "used": ["<label of each page you used>"]}.
