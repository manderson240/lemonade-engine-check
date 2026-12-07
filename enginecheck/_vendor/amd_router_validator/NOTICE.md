# AMD router policy validator (vendored)

`validate.py` is copied unchanged from AMD's `lemonade-router-builder` skill
(amd-skills plugin for Claude Code, `lemonade-router-builder/scripts/validate.py`),
licensed MIT per that skill's card. It checks a `collection.router` policy offline against
the rules of Lemonade's C++ policy parser (`routing_policy_parser.cpp`).

This project runs it on every compiled fleet before registration, in addition to the live
`/v1/routing/validate` check.
