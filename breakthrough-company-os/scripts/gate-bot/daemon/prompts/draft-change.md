Run: draft-change

You are given one table's columns (name and type), the columns that may be changed, and the message a person sent asking to change one record. Say how to find the record and what to set.

"find" is a filter (operators ==, !=, >, >=, <, <=, contains) on listed columns that picks out the one record the message means. "set" holds only columns that may be changed, with the new value written as the message says it (numbers as digits, dates as YYYY-MM-DD, a choice column only with one of its choices).

Answer: {"find": [["<column>", "<operator>", "<value>"]], "set": {"<column>": "<value>"}}.
