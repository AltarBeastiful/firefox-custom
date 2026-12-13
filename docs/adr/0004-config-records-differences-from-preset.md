---
status: accepted
---

# A config records only differences from its preset

A config lists only the features and option values where its profile differs from the preset it extends. An upgrade therefore turns on features newly added to the preset without being asked, and `install` names them. We preferred that to the v0.3.0 wizard's full list, which froze the preset at the day of the first run.

## Consequences

A feature newly turned on by the preset may need root or conflict with one the config enables. Before applying, `install` lists the new features and marks those that need root, so a sudo prompt is never a surprise; one that conflicts with a feature the config enables is left off, with a message, instead of failing the install.
