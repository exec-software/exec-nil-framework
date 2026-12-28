---
title: Field notes
aliases: [Frame budget, RGBA notes]
tags: [graphics, experiment]
---

# Field notes

[[First experiment|Open the frame budget notebook]] · [Open in Jupyter](First%20experiment.ipynb)

## What are we counting?

The renderer shows one frame while it draws another. Each pixel stores one byte each for red, green, blue and alpha. This gives **width × height × 4 × 2** bytes for the pair. Actual hardware may also need row padding, depth buffers and other resources.

## Check the result

At 1920 × 1080, two frames take 16,588,800 bytes. Subtract that from 16,777,216 bytes (16 MiB) and you have 188,416 bytes to spare.

## Experiment log

Predict the result before changing the budget. Add a row for your own screen size.

| Resolution | Budget | Prediction | Measured balance |
| --- | ---: | --- | --- |
| 1920 × 1080 | 16 MiB | Fits | 0.18 MiB free |
| 3840 × 2160 | 64 MiB | … | … |

#graphics/memory
