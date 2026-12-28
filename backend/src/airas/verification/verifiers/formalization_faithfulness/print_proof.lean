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

open Lean in
/-- 記号 declName から、型の欄をたどって届く、Rust から変換した型（Generated の下のモジュールにあるもの）。trait も、ここでは型。 -/
partial def generatedTypes (env : Environment) (found : Array Name) (declName : Name) : Array Name :=
  match env.getModuleIdxFor? declName, env.find? declName with
  | some index, some (.inductInfo info) =>
    if env.header.moduleNames[index.toNat]!.getRoot != `Generated || found.contains declName then found
    else info.ctors.foldl (init := found.push declName) fun found constructor =>
      ((env.find? constructor).map (·.type.getUsedConstants)).getD #[] |>.foldl (generatedTypes env) found
  | _, _ => found

open Lean Meta in
/-- ライブラリの部品 declName の型に値があることを、標準の公理だけで示せるか。示せる部品は、公理として置いても矛盾しない。 -/
def hasValue (declName : Name) : MetaM Bool := do
  let some proof ← synthInstance? (← mkAppM ``Nonempty #[(← getConstInfo declName).type]) | return false
  for constant in proof.getUsedConstants do
    let axioms ← collectAxioms constant
    unless axioms.all (fun a => [``propext, ``Classical.choice, ``Quot.sound].contains a) do return false
  return true

open Lean in
/-- 定理の式の先頭の ∀ の変数の型と、その後ろの式。総称の関数の定理は、型と、trait の実装を、ここで受け取る。 -/
def leadingBinders : Expr → Array Expr × Expr
  | .forallE _ type body _ => let (types, rest) := leadingBinders body; (#[type] ++ types, rest)
  | .mdata _ e => leadingBinders e
  | e => (#[], e)

open Lean in
/-- 定理の式 type の形。部品の形（Specifications.ImplementationContract）なら、仕様、Rust の側の式、一致の意味。つなぎの形（Specifications.PipelineContract）なら、Rust の側の式、正本の側の式、一致の意味。
境目の形（Specifications.InterfaceContract）なら、包む関数と包まれる関数が、function と other の名前そのものか（other は、部品とつなぎでは仕様、境目では包まれる関数）。
どれでもなければ、form は空。binders は、先頭の ∀ の変数ごとの、型の種類（型そのものなら Sort、ほかは、型の頭の記号があるモジュール）。 -/
def proofForm (env : Environment) (type : Expr) (function other : Name) : Json :=
  let mentions := fun (e : Expr) (declName : Name) => toJson (e.getUsedConstants.contains declName)
  let (binders, body) := leadingBinders type
  let kinds := binders.map fun binder =>
    if binder.isSort then "Sort"
    else ((binder.getAppFn.constName?.bind env.getModuleIdxFor?).map fun index => toString env.header.moduleNames[index.toNat]!).getD ""
  let (head, arguments) := body.getAppFnArgs
  -- 証明のファイルが形の定義（ProofForms）を import していなくても動くよう、名前は、あるかを確かめずに比べる
  let form :=
    let agreement := fun (e : Expr) => toJson ((e.getAppFn.constName?.map toString).getD "")
    if head == `Specifications.ImplementationContract && arguments.size == 8 then
      Json.mkObj [("form", "ImplementationContract"), ("rustMentionsFunction", mentions arguments[5]! function),
        ("specificationIsDeclared", toJson (arguments[4]!.getAppFn.constName? == some other)),
        ("agreement", agreement arguments[7]!)]
    else if head == `Specifications.PipelineContract && arguments.size == 10 then
      Json.mkObj [("form", "PipelineContract"), ("rustMentionsFunction", mentions arguments[7]! function),
        ("specifiedMentionsSpecification", mentions arguments[8]! other), ("agreement", agreement arguments[9]!)]
    else if head == `Specifications.InterfaceContract && arguments.size == 6 then
      Json.mkObj [("form", "InterfaceContract"), ("wrapperIsFunction", toJson (arguments[4]!.constName? == some function)),
        ("outsideIsFunction", toJson (arguments[5]!.constName? == some other))]
    else Json.mkObj [("form", "")]
  form.mergeObj (Json.mkObj [("binders", toJson kinds)])

open Lean Meta Elab Command in
/-- `#print_proof "<合言葉>" "<定理>" "<Rust から変換した関数>" "<仕様か、包まれる関数>"` は、定理の式、その形、式が使う証明のファイルの定義の場所、頼る公理、関数が受け取る型と trait を、1 行で出す。
仕様が名前で指すライブラリの部品（Library）は、型に値があると示せれば、公理に数えない。 -/
elab "#print_proof " password:str theoremName:str function:str other:str : command => liftTermElabM do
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
      let taken := ((env.find? function).map (·.type.getUsedConstants)).getD #[] |>.foldl (generatedTypes env) #[]
      pure ((Json.mkObj [("statement", toJson (toString (← ppExpr info.type))), ("definitions", Json.arr definitions),
        ("axioms", toJson (axioms.map toString)), ("functionModule", toJson functionModule), ("takenTypes", toJson (taken.map toString))]).mergeObj
        (proofForm env info.type function other.getString.toName))
    | _ => pure Json.null
  IO.println s!"PROOF {password.getString} {theoremName.getString} {answer.compress}"
