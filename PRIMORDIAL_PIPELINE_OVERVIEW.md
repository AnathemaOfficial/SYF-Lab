# Primordial Pipeline Overview

**Status**: Reference · v0.1  
**Layer**: SYF-Lab (Meta-documentation)

This document defines the **primordial scientific pipeline** of the SYF project.

It describes the logical order in which the law, its signal,  
and its experimental instruments must exist.

This is not a software stack.  
It is a **laboratory structure**.

---

## Guiding Principle

A law must exist before it can be observed.  
An observation must exist before experimentation.  
An experiment must never modify the law.

---

## Pipeline

```
SYF Core (Kernel)
    ↓ produces R
FRAME-R (Signal Framing)
    ↓ transports signal
Inoculums (Observers)
    ↓ read-only consumption
Userland (Applications)
```

---

## Layer Roles

### SYF Core
The immutable law-bearing kernel.  
Produces a deterministic invariant (R).  
Has no intent, no governance, no feedback.

### FRAME-R
Defines how the signal exists outside the law.  
Formatting, normalization, encoding only.  
No interpretation, no action.

### Inoculums
Read-only observers that consume framed signals.  
Cannot modify, control, or influence the kernel.  
Exist purely in userland.

### Userland
Application logic that may act upon observations.  
All intervention authority resides here.  
Never in kernel, never in framing layer.

---

## Boundary Rule

> If a component can be removed without invalidating the law,  
> it does not belong to SYF Core.

---

## Epistemological Order

This pipeline defines the **only valid order** of construction:

1. **Law first** — SYF Core must exist before anything else
2. **Signal second** — FRAME-R frames the output of the law
3. **Observation third** — Inoculums observe the framed signal
4. **Action last** — Userland decides what to do

No reverse dependencies are permitted.
