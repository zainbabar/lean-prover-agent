import Mathlib

-- if a and b are even, then a + b is even
theorem even_add_even (a b : ℕ) (ha : Even a) (hb : Even b) : Even (a + b) := by
  -- a = x + x and b = y + y
  obtain ⟨x, hx⟩ := ha
  obtain ⟨y, hy⟩ := hb
  -- half of a + b is x + y
  use x + y
  rw [hx, hy]
  ring

-- same proof, but linarith uses hx and hy itself, so no rw or ring
theorem even_add_even_linarith (a b : ℕ) (ha : Even a) (hb : Even b) : Even (a + b) := by
  obtain ⟨x, hx⟩ := ha
  obtain ⟨y, hy⟩ := hb
  use x + y
  linarith

-- if a is even, then a * b is even
theorem even_mul_any (a b : ℕ) (ha : Even a) : Even (a * b) := by
  -- unpack ha into two parts
  -- the actual value x, and hx is the fact that a = x + x
  obtain ⟨x, hx⟩ := ha
  unfold Even -- unfold to show definition, that a * b = r + r (even)
  -- b * a = b(x + x) = bx + bx
  use b * x -- this is the r that satisfies it
  rw [hx] -- rewrite a using the fact we obtained earlier
  ring -- both sides equal by algebra, so goal is finished

-- if n is even, then n * n is even
theorem even_sq (n : ℕ) : Even n → Even (n * n) := by
  intro hn -- assume n is even
  obtain ⟨x, hx⟩ := hn -- have fact that n = x + x
  -- want to now show that n * n = r + r
  -- n * n = (x + x) * (x + x) = 4x^2 = 2x^2 + 2x^2
  use 2 * (x * x) -- this is r, the # that satisfies it
  rw [hx]
  ring

-- shorter: n * n is just even_mul_any with b = n
theorem even_sq_2 (n : ℕ) : Even n → Even (n * n) := by
  intro hn
  exact even_mul_any n n hn
  -- or use mathlib's version
  -- exact hn.mul_right n
