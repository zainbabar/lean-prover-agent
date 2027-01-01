import Mathlib

-- 2ab is never bigger than a^2 + b^2
theorem two_ab (a b : ℝ) : 2 * a * b ≤ a ^ 2 + b ^ 2 := by
  -- (a - b)^2 = a^2 - 2ab + b^2 and we know (a - b)^2 >= 0
  have h : 0 ≤ (a - b) ^ 2 := sq_nonneg (a - b)
  -- rearranging we get what we want to prove
  -- 0 <= a^2 - 2ab + b^2  -> 2ab <= a^2 + b^2
  linarith
