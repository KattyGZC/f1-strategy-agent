"""The golden questions and `make assistant-eval` (phase 6, T15): the real model answers each
question through the local stack, and the answers are graded by code against facts checked by
hand on the clean model. It spends credits, so it runs only when the author asks; the grading
runs again for free on a saved run."""
