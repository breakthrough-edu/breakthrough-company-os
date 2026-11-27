# Real model answers from the live run

Three Sonnet answers to one burst of three test messages (a live run on a test org), kept verbatim except that the group id, the message stanza ids and the sender's name are replaced with made-up ones. Answers 1 and 3 cite each message by the random id of its `<material>` wrapper in that run, and give numbers as JSON numbers; answer 2 cites the message ids, and gives numbers as strings. `dev/fixtures/watcher/unit.mjs` and `dev/watcher-accept.py` (E65, E66) read them.

The same three messages carry the dates the live run flagged: `11月25号`, `今天` and `26 Nov`, which the model wrote as `2026-11-25`, `2026-11-18` and `2026-11-26`. Unit check D1 marks live answer 2 against them and expects no field marked not found.
