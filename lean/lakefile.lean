import Lake
open Lake DSL

package proofs

-- pinned to the mathlib commit goedel-prover-v2 is built on (lean 4.9.0-rc1)
require mathlib from git
  "https://github.com/leanprover-community/mathlib4" @ "d1d1e4b72c6e009edd97cabe1d661b021fe8eeae"
