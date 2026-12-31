import Mathlib

-- true statement, but linarith can't handle the squares by itself
theorem two_mul_le (a b : ℝ) : 2 * a * b ≤ a ^ 2 + b ^ 2 := by
  linarith
