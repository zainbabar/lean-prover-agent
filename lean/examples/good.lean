import Mathlib

-- a sum of two squares is never negative
theorem sum_sq_nonneg (a b : ℝ) : 0 ≤ a ^ 2 + b ^ 2 := by
  positivity

#print axioms sum_sq_nonneg
