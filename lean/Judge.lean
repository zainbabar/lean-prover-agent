import Lean
import Lean.Replay

-- the final check on a proof that compiled. it never runs the model's code, only reads the result.
-- usage: lean --run Judge.lean goal.olean proof.olean theorem_name

open Lean

def main (args : List String) : IO UInt32 := do
  let [goalFile, proofFile, name] := args | return 2
  let name := name.toName
  let (goal, _) ← readModuleData goalFile
  let (proof, _) ← readModuleData proofFile
  let some wanted := goal.constants.find? (·.name == name) | return 2
  -- start from mathlib alone, and have the kernel check everything in the proof again
  initSearchPath (← findSysroot)
  let mathlib ← importModules goal.imports {}
  let mut new := {}
  for c in proof.constants do
    new := new.insert c.name c
  let .ok env ← (mathlib.replay new).toBaseIO
    | IO.println "rejected"
      return 0
  -- replay skips unsafe code without telling us. so only look at what's in env now, and only
  -- accept a real theorem
  let some (.thmInfo proved) := env.find? name
    | IO.println "missing"
      return 0
  -- does the proved theorem say the same thing as the original?
  unless wanted.type == proved.type do
    IO.println "changed"
    return 0
  let (_, state) := ((Elab.Command.CollectAxioms.collect name).run env).run {}
  IO.println s!"axioms {" ".intercalate (state.axioms.toList.map toString)}"
  return 0
