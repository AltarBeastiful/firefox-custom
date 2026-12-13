---
status: accepted
---

# A config records only differences from its preset

A config lists only the features and option values where its profile differs from the preset it extends. An upgrade therefore turns on features newly added to the preset without being asked, and `install` names them. We preferred that to the v0.3.0 wizard's full list, which froze the preset at the day of the first run.
