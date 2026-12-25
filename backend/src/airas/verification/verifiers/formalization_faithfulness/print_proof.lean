-- Aeneas を import すると name が予約語になるので、変数の名前に使わない
open Lean in
/-- 記号 declName から届くもののうち、証明のファイル（Proofs の下のモジュール）にあるもの。 -/
partial def inProofFiles (env : Environment) (found : Array Name) (declName : Name) : Array Name :=
  match env.getModuleIdxFor? declName, env.find? declName with
  | some index, some info =>
    if env.header.moduleNames[index.toNat]!.getRoot != `Proofs || found.contains declName then found
    else
      let value := ((info.value?).map (·.getUsedConstants)).getD #[]
      (info.type.getUsedConstants ++ value).foldl (inProofFiles env) (found.push declName)
  | _, _ => found

open Lean Meta in
/-- ライブラリの部品 declName の型に値があることを、標準の公理だけで示せるか。示せる部品は、公理として置いても矛盾しない。 -/
def hasValue (declName : Name) : MetaM Bool := do
  let some proof ← synthInstance? (← mkAppM ``Nonempty #[(← getConstInfo declName).type]) | return false
  for constant in proof.getUsedConstants do
    let axioms ← collectAxioms constant
    unless axioms.all (fun a => [``propext, ``Classical.choice, ``Quot.sound].contains a) do return false
  return true

open Lean Meta Elab Command in
/-- `#print_proof "<合言葉>" "<定理>" "<Rust から変換した関数>" "<仕様>"` は、定理の式、式が使う証明のファイルの定義の場所、頼る公理を、1 行で出す。
仕様が名前で指すライブラリの部品（Library）は、型に値があると示せれば、公理に数えない。 -/
elab "#print_proof " password:str theoremName:str function:str specification:str : command => liftTermElabM do
  let env ← getEnv
  let declName := theoremName.getString.toName
  let answer ← match env.find? declName with
    | some (.thmInfo info) => do
      let used := info.type.getUsedConstants
      let axioms ← (← collectAxioms declName).filterM fun a => do
        if (`Specifications.Library).isPrefixOf a then return !(← hasValue a) else return true
      let definitions ← (used.foldl (inProofFiles env) #[]).filterMapM fun definition => do
        let some ranges ← findDeclarationRanges? definition | return none
        let some index := env.getModuleIdxFor? definition | return none
        return some (Json.mkObj [("module", toJson (toString env.header.moduleNames[index.toNat]!)),
          ("start", toJson ranges.range.pos.line), ("end", toJson ranges.range.endPos.line)])
      let function := function.getString.toName
      let functionModule := (env.getModuleIdxFor? function).map fun index => toString env.header.moduleNames[index.toNat]!
      pure (Json.mkObj [("statement", toJson (toString (← ppExpr info.type))), ("definitions", Json.arr definitions),
        ("axioms", toJson (axioms.map toString)), ("functionModule", toJson functionModule),
        ("mentionsFunction", toJson (used.contains function)),
        ("mentionsSpecification", toJson (used.contains specification.getString.toName))])
    | _ => pure Json.null
  IO.println s!"PROOF {password.getString} {theoremName.getString} {answer.compress}"
