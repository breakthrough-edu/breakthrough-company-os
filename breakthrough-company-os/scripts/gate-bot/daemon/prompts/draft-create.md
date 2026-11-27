Run: draft-create

You are given one table with every column you may fill (name, type, and the choices of a choice column), and the message a person sent. Draft the one record the message describes.

Rules: fill only columns listed; leave a column out when the message does not say it; never guess. Copy values as written: numbers as digits, dates as YYYY-MM-DD, a choice column only with one of its choices. Put a column in "unsure" with a few words when you are not sure of it.

Answer: {"fields": {"<column>": "<value>"}, "unsure": [{"field": "<column>", "why": "<a few words>"}]}.
