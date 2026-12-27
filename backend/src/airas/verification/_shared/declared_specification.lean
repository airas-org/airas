open Lean Meta in
/-- 仕様 name の値。引数のある仕様（つなぎの正本は、部品と、外部にしてもらうことを、引数で受け取る）は、引数に変数を置く。仕様でなければ、失敗する。 -/
def withSpecification {α : Type} (name : Name) (k : Expr → MetaM α) : MetaM α := do
  let info ← getConstInfo name
  unless info.levelParams.isEmpty do throwError "{name} に、宇宙の変数がある"
  forallTelescope info.type fun arguments result => do
    unless result.isConstOf ``Specifications.Specification do throwError "{name} が、仕様（Specification）でない"
    k (mkAppN (mkConst name) arguments)

open Lean Elab Command in
/-- 仕様 S の検査。名前が、テンプレートの型の定義として通っているか（検査 1）と、
頼っている、中身の無い宣言（検査 2）を、1 行で出す。合言葉は、検証器が、実行のたびに決める。 -/
elab "#check_specification " password:str id:ident : command => do
  let line ← try
      let name ← liftCoreM <| realizeGlobalConstNoOverloadWithInfo id
      let isSpecification ← liftTermElabM do
        try withSpecification name fun _ => pure true
        catch _ => pure false
      if !isSpecification then pure s!"{id.getId} built=false"
      else
        let axioms ← collectAxioms name
        -- エラーのある定義は、Lean が、穴（sorry）で埋めて残す。穴に頼る仕様は、通っていない
        if axioms.contains ``sorryAx then pure s!"{id.getId} built=false" else
        let isLibrary := fun (a : Name) => (`Specifications.Library).isPrefixOf a
        let standard := [``propext, ``Classical.choice, ``Quot.sound]
        let outside := axioms.filter fun a => !standard.contains a && !isLibrary a
        let names := fun (list : Array Name) => ",".intercalate (list.toList.map toString)
        pure s!"{id.getId} built=true outside=[{names outside}] library=[{names (axioms.filter isLibrary)}]"
    catch _ => pure s!"{id.getId} built=false"
  logInfo s!"SPECIFICATION_CHECK {password.getString} {line}"

open Lean Meta in
/-- 型を、別名をほどいて、JSON にする。定数は c（名前）と a（引数）、数は n、関数の型は pi（引数の型と、返り値の型）。
帰納型（structure、列挙など）の定数には、inductive を付ける。ほかの形（依存する関数の型など）は、x に、表示の文字を入れる。 -/
partial def interfaceTerm (e : Expr) : MetaM Json := do
  let e ← whnf e
  match e with
  | .lit (.natVal n) => return Json.mkObj [("n", n)]
  | .forallE _ domain body _ =>
    if body.hasLooseBVars then return Json.mkObj [("x", toString (← ppExpr e))]
    return Json.mkObj [("pi", Json.arr #[← interfaceTerm domain, ← interfaceTerm body])]
  | _ =>
    match e.getAppFn with
    | .const name _ =>
      let isInductive := ((← getEnv).find? name).any (·.isInductive)
      let fields : List (String × Json) := [("c", Json.str (toString name)), ("a", Json.arr (← e.getAppArgs.mapM interfaceTerm))]
      return Json.mkObj (fields ++ if isInductive then [("inductive", Json.bool true)] else [])
    | _ => return Json.mkObj [("x", toString (← ppExpr e))]

open Lean Elab Command Meta in
/-- 仕様の入力と出力の型を、1 行で出す。型の検証が、実験コードの型注釈と突き合わせるのに使う。 -/
elab "#print_interface " password:str id:ident : command => do
  let line ← try
      let name ← liftCoreM <| realizeGlobalConstNoOverloadWithInfo id
      liftTermElabM do withSpecification name fun specification => do
        let input ← interfaceTerm (← mkAppM ``Specifications.Specification.Input #[specification])
        let output ← interfaceTerm (← mkAppM ``Specifications.Specification.Output #[specification])
        pure s!"{id.getId} {(Json.mkObj [("input", input), ("output", output)]).compress}"
    catch _ => pure s!"{id.getId} error"
  logInfo s!"SPECIFICATION_INTERFACE {password.getString} {line}"

open Lean Meta in
/-- 入力の型を、右に入れ子の組（A × B × C）として、count 個に分ける。分けられなければ none。 -/
partial def splitProduct (type : Expr) : Nat → MetaM (Option (List Expr))
  | 0 | 1 => return some [type]
  | count + 1 => do
    let type ← whnf type
    match_expr type with
    | Prod first rest => return (← splitProduct rest count).map (first :: ·)
    | _ => return none

open Lean Meta in
/-- 範囲の本体を、∧ で分ける。True は除く。 -/
partial def rangeConjuncts (e : Expr) : List Expr :=
  match e.and? with
  | some (left, right) => rangeConjuncts left ++ rangeConjuncts right
  | none => if e.isConstOf ``True then [] else [e]

open Lean Meta in
/-- 条件が、変数 x と、変数を含まない境界の比べなら、(Field の欄の名前, 境界) の並び。ほかの形は none。
欄は ge、gt、le、lt、min_length（x ≠ "" と x ≠ [] は、長さ 1 以上）。 -/
def rangeBounds (condition x : Expr) : MetaM (Option (List (String × Expr))) := do
  let side := fun (subject bound : Expr) (kind : String) =>
    if subject == x && !bound.hasFVar then some [(kind, bound)] else none
  let either := fun (left right : Expr) (whenLeft whenRight : String) =>
    (side left right whenLeft).orElse fun _ => side right left whenRight
  let empty := fun (e : Expr) => e.consumeMData matches .lit (.strVal "") || e.consumeMData.isAppOfArity ``List.nil 1
  match_expr condition with
  | LE.le _ _ left right => return either left right "le" "ge"
  | LT.lt _ _ left right => return either left right "lt" "gt"
  | GE.ge _ _ left right => return either left right "ge" "le"
  | GT.gt _ _ left right => return either left right "gt" "lt"
  | Ne _ left right =>
    return if left == x && empty right || right == x && empty left then some [("min_length", mkNatLit 1)] else none
  | Membership.mem _ _ _ set element =>
    if element != x || set.hasFVar then return none
    let bounds := match set.getAppFn.constName?, set.getAppArgs with
      | some ``Set.Icc, #[_, _, lower, upper] => some [("ge", lower), ("le", upper)]
      | some ``Set.Ico, #[_, _, lower, upper] => some [("ge", lower), ("lt", upper)]
      | some ``Set.Ioc, #[_, _, lower, upper] => some [("gt", lower), ("le", upper)]
      | some ``Set.Ioo, #[_, _, lower, upper] => some [("gt", lower), ("lt", upper)]
      | some ``Set.Ici, #[_, _, lower] => some [("ge", lower)]
      | some ``Set.Ioi, #[_, _, lower] => some [("gt", lower)]
      | some ``Set.Iic, #[_, _, upper] => some [("le", upper)]
      | some ``Set.Iio, #[_, _, upper] => some [("lt", upper)]
      | _, _ => none
    return bounds
  | _ => return none

open Lean Meta in
/-- 範囲（inputRange か outputRange）を、構成と値に当て、仕様の定義と、組の分解（fun _ (a, b) => …）をほどき、
∧ で分けた条件ごとに JSON にする。arguments は、条件が含む変数の名前。bounds は、Field で書ける形のときだけ付く。 -/
def rangeConditions (range configuration value : Expr) (inputs : Array Expr) : MetaM Json := do
  let body := (← whnf range).beta #[configuration, value]
  let body ← transform body (pre := fun e => do
    match ← reduceMatcher? e with
    | .reduced reduced => return .visit reduced.headBeta
    | _ => return .continue)
  let conditions ← (rangeConjuncts body).toArray.mapM fun condition => do
    let mentioned := inputs.filter fun input => condition.containsFVar input.fvarId!
    let names ← mentioned.mapM fun input => return Json.str (toString (← input.fvarId!.getUserName))
    let bounds ← if h : mentioned.size = 1 then rangeBounds condition mentioned[0] else pure none
    let fields : List (String × Json) := [("arguments", Json.arr names), ("text", Json.str (toString (← ppExpr condition)))]
    match bounds with
    | some list =>
      let shown ← list.toArray.mapM fun (kind, bound) => return Json.mkObj [("kind", kind), ("bound", toString (← ppExpr bound))]
      return Json.mkObj (fields ++ [("bounds", Json.arr shown)])
    | none => return Json.mkObj fields
  return Json.arr conditions

open Lean Meta in
/-- 文字の字面の並びを読む。 -/
partial def stringLiterals (e : Expr) : MetaM (List String) := do
  let e ← whnf e
  if e.isAppOfArity ``List.nil 1 then return []
  if e.isAppOfArity ``List.cons 3 then
    let .lit (.strVal head) ← whnf e.appFn!.appArg! | throwError "文字の字面の並びでない"
    return head :: (← stringLiterals e.appArg!)
  throwError "文字の字面の並びでない"

open Lean Meta in
/-- 仕様の入力と出力の範囲を、∧ で分けた条件の JSON。arguments は、入力の変数の名前（実装の宣言の inputs）。返り値の変数は result。 -/
def rangesJson (specification : Expr) (arguments : Array Name) : MetaM Json := do
  let configuration ← mkAppM ``Specifications.Specification.configuration #[specification]
  -- 入力の引数が無いときも、入力の値は要る。その変数は、条件の引数として数えない
  let names := if arguments.isEmpty then #[`input] else arguments
  let some types ← splitProduct (← mkAppM ``Specifications.Specification.Input #[specification]) names.size
    | throwError "仕様の入力を、{names.size} 個の引数に分けられない"
  withLocalDeclsDND (names.zip types.toArray) fun inputs => do
    let value ← inputs.pop.foldrM (fun first rest => mkAppM ``Prod.mk #[first, rest]) inputs.back!
    let input ← rangeConditions (← mkAppM ``Specifications.Specification.inputRange #[specification]) configuration value
      (if arguments.isEmpty then #[] else inputs)
    withLocalDeclD `result (← mkAppM ``Specifications.Specification.Output #[specification]) fun result => do
      let output ← rangeConditions (← mkAppM ``Specifications.Specification.outputRange #[specification]) configuration result #[result]
      return Json.mkObj [("input", input), ("output", output)]

open Lean Meta in
/-- 構成の値を、JSON にする。ライブラリの部品（Library の下の定数）と、その適用は、library（ライブラリでの名前）と a（引数の表示の文字）。
並び（List）は list、構造体の値は fields（欄の名前と、値の組の並び）。ほかの値（数、文字、定義の名前など）は、text（表示の文字）。 -/
partial def configurationTerm (e : Expr) : MetaM Json := do
  let e := (← instantiateMVars e).consumeMData
  let shown := fun (e : Expr) => return Json.str (toString (← ppExpr e))
  if e.isAppOfArity ``List.nil 1 then return Json.mkObj [("list", Json.arr #[])]
  if e.isAppOfArity ``List.cons 3 then
    let rest := ((← configurationTerm e.appArg!).getObjValD "list").getArr?.toOption.getD #[]
    return Json.mkObj [("list", Json.arr (#[← configurationTerm e.appFn!.appArg!] ++ rest))]
  let some name := e.getAppFn.constName? | return Json.mkObj [("text", ← shown e)]
  if (`Specifications.Library).isPrefixOf name then
    let library := name.replacePrefix `Specifications.Library .anonymous
    return Json.mkObj [("library", Json.str (toString library)), ("a", Json.arr (← e.getAppArgs.mapM shown))]
  if let some (.ctorInfo constructor) := (← getEnv).find? name then
    if isStructure (← getEnv) constructor.induct then
      let values := e.getAppArgs.extract constructor.numParams e.getAppArgs.size
      let fields ← ((getStructureFields (← getEnv) constructor.induct).zip values).mapM fun (field, value) =>
        return Json.arr #[Json.str (toString field), ← configurationTerm value]
      return Json.mkObj [("fields", Json.arr fields)]
  return Json.mkObj [("text", ← shown e)]

open Lean Elab Command Meta in
/-- 仕様の構成を、1 行で出す。構成の検証が、実験コードと突き合わせるのに使う。 -/
elab "#print_configuration " password:str id:ident : command => do
  let line ← try
      let name ← liftCoreM <| realizeGlobalConstNoOverloadWithInfo id
      liftTermElabM do withSpecification name fun specification => do
        let configuration ← whnf (← mkAppM ``Specifications.Specification.configuration #[specification])
        pure s!"{id.getId} {(← configurationTerm configuration).compress}"
    catch error => pure s!"{id.getId} error {(← error.toMessageData.toString).replace "\n" " "}"
  logInfo s!"SPECIFICATION_CONFIGURATION {password.getString} {line}"

open Lean Elab Command Meta in
/-- `#print_implementations "<合言葉>" Declarations` は、モジュール Declarations の中の、実装の宣言（DeclaredImplementation）を、1 つずつ 1 行で出す。
実験コードを読む検証器が、どのファイルの、どの関数を、どの仕様と比べるかと、証明が頼ってよいクレートを決めるのに使う。仕様の範囲は、変数の名前が実装の引数の名前なので、ここで一緒に出す。 -/
elab "#print_implementations " password:str module:ident : command => liftTermElabM do
  let env ← getEnv
  let some index := env.getModuleIdx? module.getId | throwError "モジュール {module.getId} が import されていない"
  let found ← IO.mkRef (#[] : Array Expr)
  for (name, info) in env.constants.map₁.toList do
    unless env.getModuleIdxFor? name == some index do continue
    let .defnInfo definition := info | continue
    definition.value.forEach fun e => do
      if e.isAppOfArity ``MlReliabilityConditions.DeclaredImplementation.mk 6 then found.modify (·.push e)
  for e in ← found.get do
    let line ← try
        let #[name, file, inputs, specification, _, crates] := e.getAppArgs | throwError "欄の数が違う"
        let text := fun (e : Expr) => do
          let .lit (.strVal value) ← whnf e | throwError "{e} が、文字の字面でない"
          pure value
        let inputs ← stringLiterals inputs
        let specification ← text specification
        let crates ← stringLiterals crates
        let ranges ← try
            withSpecification (`Specifications ++ specification.toName) fun specified =>
              rangesJson specified (inputs.toArray.map Name.mkSimple)
          catch error => pure (Json.mkObj [("error", Json.str ((← error.toMessageData.toString).replace "\n" " "))])
        pure (Json.mkObj [("name", Json.str (← text name)), ("file", Json.str (← text file)),
          ("inputs", Json.arr (inputs.map Json.str).toArray), ("specification", Json.str specification),
          ("crates", Json.arr (crates.map Json.str).toArray), ("ranges", ranges)]).compress
      catch error => pure s!"error {(← error.toMessageData.toString).replace "\n" " "}"
    IO.println s!"DECLARED_IMPLEMENTATION {password.getString} {line}"

open Lean Meta in
/-- 宣言の値の JSON。構造体は欄の名前の object、並びは array、組は 2 つの要素の array、Option は null か中身。
有理数は、記録（values.json）と同じく「分子/分母」の文字（整数なら分子だけ）。関数、型、命題のように値を書けないものは、出さない。 -/
unsafe def declaredJson? (e : Expr) : MetaM (Option Json) := do
  let type ← whnf (← inferType e)
  if type.isForall || type.isSort || (← isProp type) then return none
  try
    match type.getAppFn.constName? with
    | some ``String => return some (Json.str (← evalExpr String type e))
    | some ``Nat => return some (toJson (← evalExpr Nat type e))
    | some ``Int => return some (toJson (← evalExpr Int type e))
    | some ``Bool => return some (toJson (← evalExpr Bool type e))
    | some ``Float => return some (toJson (← evalExpr Float type e))
    | some ``Rat =>
      let q ← evalExpr Rat type e
      return some (Json.str (if q.den == 1 then toString q.num else s!"{q.num}/{q.den}"))
    | some ``Prod => return some (Json.arr #[(← declaredJson? (← mkAppM ``Prod.fst #[e])).getD .null,
                                             (← declaredJson? (← mkAppM ``Prod.snd #[e])).getD .null])
    | some ``Option =>
      match (← whnfD e).getAppFnArgs with
      | (``Option.some, #[_, inner]) => return some ((← declaredJson? inner).getD .null)
      | (``Option.none, _) => return some Json.null
      | _ => return none
    | some ``List => return (← elements e).map Json.arr
    | some name =>
      unless isStructure (← getEnv) name do return none
      let fields ← (getStructureFieldsFlattened (← getEnv) name (includeSubobjectFields := false)).filterMapM fun field => do
        return (← declaredJson? (← mkProjection e field)).map (field.toString, ·)
      return some (Json.mkObj fields.toList)
    | none => return none
  catch _ => return none
where
  elements (e : Expr) : MetaM (Option (Array Json)) := do
    match (← whnfD e).getAppFnArgs with
    | (``List.cons, #[_, head, tail]) => return (← elements tail).map (#[(← declaredJson? head).getD .null] ++ ·)
    | (``List.nil, _) => return some #[]
    | _ => return none

open Lean Meta Elab Command in
/-- `#declared "<合言葉>" Declarations` は、モジュール Declarations の、名前空間の外にある、引数の無い値の定義を、名前 → 値の JSON の object にし、
合言葉の付いた 1 行（DECLARED <合言葉> <JSON>）で出す。
論文の `\decl{鍵}` は、これを引く。 -/
elab "#declared " password:str module:ident : command => liftTermElabM do
  let env ← getEnv
  let some index := env.getModuleIdx? module.getId | throwError "モジュール {module.getId} が import されていない"
  let mut values := #[]
  for (name, info) in env.constants.map₁.toList do
    unless env.getModuleIdxFor? name == some index && name.isAtomic && !name.isInternal && info.levelParams.isEmpty do continue
    let .defnInfo _ := info | continue
    if ← isInstance name then continue
    if let some value ← unsafe declaredJson? (mkConst name) then
      values := values.push (name.toString, value)
  IO.println s!"DECLARED {password.getString} {(Json.mkObj (values.qsort (·.1 < ·.1)).toList).compress}"
