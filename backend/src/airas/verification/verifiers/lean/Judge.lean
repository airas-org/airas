import Lean
import MlReliabilityConditions
/-! ターゲット主張の判定。`#loadRecord "../values.json"` で記録のファイルを読み、`#judge T0 Values.record` で、T0 の木を、Lean の定義のとおりにたどり、節ごとの判定を JSON で出す。

- ターゲット主張のファイル（モジュール TargetClaims と、論文の主張の PaperClaims）の定義のうち、名前が C と数字のもの（C3 など）は C、ほかは T。
  C は、ML研究の信頼性条件の定義に、この研究の引数を渡した命題。定義を開いて、その「かつ」の項（R）を子にする。T は、展開して「かつ」の項に分ける。
- commit の条件（CommitCondition）も、展開して「かつ」の項に分ける。CommitCondition は R で、子を持つ。
- それ以外の項は、信頼性条件の行（R）か、論理・数学の式（math。Lean の標準ライブラリの記号で始まる項。名前は式そのもの）。
  R と式は、決定手続き（Decidable）で真偽を計算する。公理（Axioms のファイルに置いた、中身の無い記号）に行き着く R は、公理とする。
- 未検証（unverified）にする項:
  - 式か、その決定手続きが、証明や計算を省く書き方に頼る項（sorry、Lean の標準の 3 つのほかの axiom、implemented_by・extern・unsafe の付いた定義）。計算する前に、未検証にする。
  - ライブラリと検証機構のファイルの外に csimp があるときの、すべての項（csimp は、どの計算にも効きうる）。
  - 真偽を計算できず、公理にも行き着かない項（Axioms のファイルの外に置いた、中身の無い記号など）。
- 節の判定: 偽の子があれば偽。未検証の子があれば未検証。ほかは真（公理の子があれば、公理に頼る真）。
- 偽の R の反例: 本体が「どの x ∈ L でも P x」なら、P を満たさない L の要素の番号（入れ子なら、内側の番号も）。「かつ」なら、偽の項の反例。
  「どの x ∈ L でも P x」は、L を先頭から 1 回なめて P を満たさない要素を集め、その有無で真偽を決める（真偽と反例を 1 回の計算で出す）。
- 計算の前に、束縛変数（x など）の内側にあって、その変数によらない値の部分（例: P の中の、記録から作った並び）を、補助の定数に置き換える。
  インタプリタは引数の無い定数を 1 回だけ計算するので、x ごとに同じ値を計算し直さない。定数は元の式そのものなので、真偽は変わらない。
  置き換えは計算に渡す写しにだけ行い、反例の表示には元の式を使う。

- 記録（Values.record）は Lean のソースにせず、`#loadRecord` が読んだ値を、計算のときにだけ返す。記録の値は、項の組み立てにもコンパイルにも入らない。
- C の節には、判定にかかった秒数（seconds）を付ける。

`#declared "<合言葉>" Declarations` は、宣言の、名前空間の外にある値の定義を JSON で出す（論文の `\decl{鍵}` が引く）。 -/

open Lean Meta Elab Command

namespace Judge

deriving instance Inhabited for MlReliabilityConditions.Record

/-- `#loadRecord` が読んだ記録。 -/
initialize loadedRecord : IO.Ref (Option MlReliabilityConditions.Record) ← IO.mkRef none

@[never_extract]
unsafe def readRecordImpl (_ : Unit) : MlReliabilityConditions.Record :=
  match unsafeBaseIO loadedRecord.get with
  | some record => record
  | none => panic! "記録が読まれていない（#loadRecord を先に動かす）"

/-- `#loadRecord` が読んだ記録。カーネルからは中身が見えず、計算のときにだけ値を返す。 -/
@[never_extract, implemented_by readRecordImpl]
opaque readRecord : Unit → MlReliabilityConditions.Record

structure Node where
  name : String
  kind : String
  verdict : String
  reason : String
  children : Array Node
  -- C が引数を渡した、信頼性条件の定義の名前（C のほかは空）
  definition : String := ""
  -- 偽の R の反例（R のほかは空）
  counterexamples : Array String := #[]
  -- C の判定にかかったミリ秒（C のほかは none）
  milliseconds : Option Nat := none

partial def Node.toJson (node : Node) : Json :=
  Json.mkObj (([("name", node.name), ("kind", node.kind), ("verdict", node.verdict), ("reason", node.reason), ("definition", node.definition),
               ("counterexamples", Json.arr (node.counterexamples.map Json.str)), ("children", Json.arr (node.children.map Node.toJson))] : List (String × Json))
              ++ (node.milliseconds.map fun ms => [("seconds", Json.num ⟨((ms / 100 : Nat) : Int), 1⟩)]).getD [])

partial def conjuncts (e : Expr) : List Expr :=
  match e.getAppFnArgs with
  | (``And, #[a, b]) => conjuncts a ++ conjuncts b
  | _ => [e]

def shortName (name : Name) : String :=
  (name.replacePrefix `MlReliabilityConditions .anonymous).toString

/-- 定義を 1 段展開した本体。定義でなければ none。 -/
def unfold? (e : Expr) : MetaM (Option Expr) := do
  match ← unfoldDefinition? e with
  | some body => return some body.headBeta
  | none => return none

/-- 中身の無い記号（opaque、axiom）か。 -/
def hasNoDefinition (name : Name) : MetaM Bool := do
  match (← getEnv).find? name with
  | some (.opaqueInfo _) | some (.axiomInfo _) => return true
  | _ => return false

/-- 公理か（Axioms のファイルに置いた、中身の無い記号）。ほかのファイルに置いた中身の無い記号は、公理ではない。 -/
def isAxiom (name : Name) : MetaM Bool := do
  let env ← getEnv
  let some index := env.getModuleIdxFor? name | return false
  return (← hasNoDefinition name) && env.header.moduleNames[index.toNat]! == `MlReliabilityConditions.Axioms

/-- 展開しきった本体の先頭が、公理か（公理の行）。含意なら、結論を見る。「かつ」なら、どの項も公理の行か。 -/
partial def reachesAxiom (e : Expr) : MetaM Bool := do
  let e ← whnfR e
  if e.isForall then
    return ← forallTelescope e fun _ body => reachesAxiom body
  if let (``And, #[a, b]) := e.getAppFnArgs then
    return (← reachesAxiom a) && (← reachesAxiom b)
  match e.getAppFn.constName? with
  | some name =>
    if ← isAxiom name then return true
    match ← unfold? e with
    | some body => reachesAxiom body
    | none => return false
  | none => return false

/-- 補助の定数にする値か。関数、型、証明、記号 1 つ、数のリテラルは、置き換えない。 -/
def worthHoisting (e : Expr) : MetaM Bool := do
  unless e.isApp || e.isProj do return false
  if e.hasFVar || e.hasMVar || e.hasLevelParam || e.isAppOf ``OfNat.ofNat then return false
  try
    let type ← whnfR (← inferType e)
    if type.isForall || type.isSort then return false
    return !(← isProp type)
  catch _ => return false

/-- e を値とする補助の定数（名前は e のハッシュ。同じ式には同じ定数）。作れない（コンパイルできない式など）ときは none。 -/
def hoistedConstant? (e : Expr) : MetaM (Option Expr) := do
  let name := Name.mkNum `Judge.hoisted e.hash.toNat
  if let some info := (← getEnv).find? name then
    return if info.value? == some e then some (mkConst name) else none
  let state ← Meta.saveState
  try
    let type ← inferType e
    -- native_decide の補助の定義（Lean.Meta.Native）と同じく、同期でコンパイルして、失敗をここで受ける
    modifyEnv (markMeta · name)
    let synchronous (options : Options) :=
      Compiler.compiler.relaxedMetaCheck.set (Compiler.compiler.postponeCompile.set (Elab.async.set options false) false) true
    withOptions synchronous do
      addAndCompile (.defnDecl { name, levelParams := [], type, value := e, hints := .abbrev, safety := .safe })
    return some (mkConst name)
  catch _ =>
    state.restore
    return none

/-- hoist の本体。inside は、束縛変数の内側か。 -/
partial def hoistIn (inside : Bool) (e : Expr) : MetaM Expr := do
  if inside && !e.hasLooseBVars && (← worthHoisting e) then
    if let some constant ← hoistedConstant? e then return constant
  match e with
  | .app f a => return e.updateApp! (← hoistIn inside f) (← hoistIn inside a)
  | .lam _ type body _ => return e.updateLambdaE! (← hoistIn inside type) (← hoistIn true body)
  | .forallE _ type body _ => return e.updateForallE! (← hoistIn inside type) (← hoistIn true body)
  | .letE _ type value body _ => return e.updateLetE! (← hoistIn inside type) (← hoistIn inside value) (← hoistIn true body)
  | .mdata _ inner => return e.updateMData! (← hoistIn inside inner)
  | .proj _ _ inner => return e.updateProj! (← hoistIn inside inner)
  | _ => return e

/-- e の中で、束縛変数の内側にあって、その変数によらない値の部分を、補助の定数に置き換える（いちばん大きな部分を 1 つの定数に）。 -/
def hoist (e : Expr) : MetaM Expr := hoistIn false e

unsafe def decideProp (e : Expr) : MetaM (Except String Bool) := do
  let instance? ← try some <$> synthInstance (mkApp (mkConst ``Decidable) e) catch _ => pure none
  match instance? with
  | none => return .error "決定手続きが無い"
  | some inst =>
    try
      return .ok (← evalExpr Bool (mkConst ``Bool) (← hoist (mkApp2 (mkConst ``Decidable.decide) e inst)))
    catch error => return .error s!"計算できない: {← error.toMessageData.toString}"

/-- 含意 p → q で、p が偽なら、真（その場合でないとき）。 -/
unsafe def vacuous (e : Expr) : MetaM Bool := do
  let e ← whnfR e
  match e with
  | .forallE _ premise _ _ =>
    if e.isArrow then
      return (← decideProp premise) matches .ok false
    return false
  | _ => return false

/-- 反例を出す要素の数の上限（どの x ∈ L でも、の 1 段ごと）。 -/
def counterexampleLimit : Nat := 20

/-- x ∈ L の L（x が要素の側にあるとき）。 -/
def memberList? (premise x : Expr) : Option Expr :=
  match premise.getAppFnArgs with
  | (``Membership.mem, #[_, _, _, a, b]) => if b == x then some a else if a == x then some b else none
  | _ => none

universe u

/-- p を満たす要素の番号（0 から数える）。l を先頭から 1 回なめる。 -/
def indicesWhere {α : Type u} (p : α → Bool) (l : List α) : List Nat :=
  (l.foldl (fun (acc : List Nat × Nat) x => (if p x then acc.2 :: acc.1 else acc.1, acc.2 + 1)) ([], 0)).1.reverse

mutual
/-- 項の真偽と、偽なら反例を、1 回の計算で出す。決定手続きが無い、計算できないときは、その理由。
- 「かつ」は、項ごとに計算する。反例は、偽の項の反例。
- 「どの x ∈ L でも P x」は、P を満たさない L の要素を集める（everyMember?）。
- ほかの形は、決定手続きで真偽だけを計算する。反例は出さない。 -/
unsafe def evaluate (e : Expr) : MetaM (Except String (Bool × Array String)) := do
  let unfolded ← whnfR e
  if let (``And, #[a, b]) := unfolded.getAppFnArgs then
    let left ← evaluate a
    let right ← evaluate b
    if let (.ok (l, leftFound), .ok (r, rightFound)) := (left, right) then
      return .ok (l && r, (if l then #[] else leftFound) ++ (if r then #[] else rightFound))
    -- 項のどれかが計算できなければ、全体を決定手続きで計算し、計算できた偽の項の反例を付ける
    let found := [left, right].foldl (fun found part => match part with | .ok (false, more) => found ++ more | _ => found) (#[] : Array String)
    return (← decideProp e).map (·, found)
  let member ← try everyMember? unfolded catch _ => pure none
  if let some result := member then
    return .ok result
  return (← decideProp e).map (·, #[])

/-- 「どの x ∈ L でも P x」の真偽と反例。L を 1 回なめて P を満たさない要素の番号を集め、無ければ真。
反例は、その要素が記録の L の何番目か（1 から数える。入れ子なら、内側の番号も）。形が違う、決定手続きが無いときは none。 -/
unsafe def everyMember? (e : Expr) : MetaM (Option (Bool × Array String)) := do
  let .forallE name type body info := e | return none
  withLocalDecl name info type fun x => do
    let .forallE _ premise rest _ := body.instantiate1 x | return none
    if rest.hasLooseBVars then return none
    let some list := memberList? premise x | return none
    if list.containsFVar x.fvarId! then return none
    let inst ← synthInstance (mkApp (mkConst ``Decidable) rest)
    let test ← mkLambdaFVars #[x] (mkApp (mkConst ``not) (mkApp2 (mkConst ``Decidable.decide) rest inst))
    let failing ← evalExpr (List Nat) (mkApp (mkConst ``List [Level.zero]) (mkConst ``Nat)) (← hoist (← mkAppM ``indicesWhere #[test, list]))
    -- 外の段の要素の中の並びは、「その中」と書く
    let printed ← ppExpr list
    let shown := if list.isAppOf ``List.getD then "その中" else s!"{printed} "
    let mut found := #[]
    for i in failing.take counterexampleLimit do
      let element ← mkAppM ``List.getD #[list, mkNatLit i, ← mkAppOptM ``Inhabited.default #[type, none]]
      let inner := match (← evaluate (rest.replaceFVar x element)) with
        | .ok (_, more) => more
        | .error _ => #[]
      let here := s!"{shown}の {i + 1} 番目"
      found := found ++ (if inner.isEmpty then #[here] else inner.map (s!"{here}、" ++ ·))
    if failing.length > counterexampleLimit then
      found := found.push s!"{shown}の、ほか {failing.length - counterexampleLimit} 個"
    return some (failing.isEmpty, found)
end

/-- 記号ごとの、頼れない書き方（untrustedIn の結果）。同じ記号を 2 回たどらない。 -/
initialize untrustedMemo : IO.Ref (NameMap (Array String)) ← IO.mkRef {}

/-- 検証機構のファイル（中をたどらない。判定器が記録を読む所の implemented_by は、ここにある）。 -/
def mechanismModules : List Name :=
  [`Judge, `MlReliabilityConditions, `MlReliabilityConditions.Types, `MlReliabilityConditions.Axioms,
   `MlReliabilityConditions.LogicalPredicates, `MlReliabilityConditions.ProcessPredicates, `CodeSpecificationTemplate]

/-- Lean と Mathlib、Mathlib が使うライブラリの、モジュールの根。ここに無いライブラリが増えたら、その中の定義は、研究のファイルの定義と同じに扱われる。 -/
def trustedLibraryRoots : List Name :=
  [`Init, `Std, `Lean, `Mathlib, `Batteries, `Aesop, `Qq, `ProofWidgets, `Plausible, `ImportGraph, `LeanSearchClient, `Cli]

/-- ライブラリか、検証機構のファイルか。 -/
def isTrustedModule (module : Name) : Bool :=
  trustedLibraryRoots.contains module.getRoot || mechanismModules.contains module

/-- ライブラリか、検証機構のファイルの記号か。 -/
def isTrustedConstant (name : Name) : MetaM Bool := do
  let env ← getEnv
  let some index := env.getModuleIdxFor? name | return false
  return isTrustedModule env.header.moduleNames[index.toNat]!

/-- name が頼る、証明や計算を省く書き方: sorry、Lean の標準の 3 つのほかの axiom、計算の中身を別の定義に差し替える属性（implemented_by、extern）、unsafe。
ライブラリと検証機構のファイルの記号の中は、たどらない。 -/
partial def untrustedIn (name : Name) : StateT (NameMap (Array String)) MetaM (Array String) := do
  if let some found := (← get).find? name then return found
  modify (·.insert name #[])
  let env ← getEnv
  let found ← (do
    if name == ``sorryAx then return #["sorry"]
    let some info := env.find? name | return #[]
    if ← isTrustedConstant name then
      if let .axiomInfo _ := info then
        return if [``propext, ``Classical.choice, ``Quot.sound].contains name then #[] else #[s!"axiom {name}"]
      return #[]
    if let .axiomInfo _ := info then return #[s!"axiom {name}"]
    let mut found : Array String := #[]
    if info.isUnsafe then found := found.push s!"unsafe {name}"
    if (Compiler.getImplementedBy? env name).isSome then found := found.push s!"implemented_by {name}"
    if isExtern env name then found := found.push s!"extern {name}"
    let value := match info with
      | .defnInfo v => some v.value
      | .thmInfo v => some v.value
      | .opaqueInfo v => some v.value
      | _ => none
    for constant in info.type.getUsedConstants ++ (value.map (·.getUsedConstants)).getD #[] do
      for other in ← untrustedIn constant do
        unless found.contains other do found := found.push other
    return found : StateT (NameMap (Array String)) MetaM (Array String))
  modify (·.insert name found)
  return found

/-- ライブラリと検証機構のファイルの外に置かれた csimp（コンパイルのときに、関数を別の関数に置き換える定理）。どの計算にも効きうるので、あれば、どの項も頼れない。 -/
def csimpOutsideMechanism : MetaM (Array String) := do
  let env ← getEnv
  let mut found := #[]
  -- ライブラリと検証機構のファイルは飛ばし、ほかのファイルの定義だけを見る
  for index in [0:env.header.moduleNames.size] do
    if isTrustedModule env.header.moduleNames[index]! then continue
    for name in env.header.moduleData[index]!.constNames do
      if Compiler.hasCSimpAttribute env name then found := found.push s!"csimp {name}"
  return found

/-- 項 e と、その決定手続きが頼る、証明や計算を省く書き方。 -/
def untrustedDependencies (e : Expr) : MetaM (Array String) := do
  let instance? ← try some <$> synthInstance (mkApp (mkConst ``Decidable) e) catch _ => pure none
  let mut found ← csimpOutsideMechanism
  let mut memo ← untrustedMemo.get
  for constant in e.getUsedConstants ++ (instance?.map (·.getUsedConstants)).getD #[] do
    let (more, next) ← (untrustedIn constant).run memo
    memo := next
    for other in more do
      unless found.contains other do found := found.push other
  untrustedMemo.set memo
  return found

unsafe def judgeLeaf (name : String) (kind : String) (e : Expr) : MetaM Node := do
  -- 証明や計算を省く書き方に頼る項は、計算する前に、未検証にする
  let untrusted ← untrustedDependencies e
  unless untrusted.isEmpty do
    return { name, kind, verdict := "unverified", reason := s!"証明や計算を省く書き方に頼る: {", ".intercalate untrusted.toList}", children := #[] }
  match ← evaluate e with
  | .ok (result, found) =>
    return { name, kind, verdict := if result then "true" else "false", reason := "", children := #[],
             counterexamples := if result then #[] else found }
  | .error reason =>
    if ← vacuous e then return { name, kind, verdict := "true", reason := "その場合でない", children := #[] }
    if ← reachesAxiom e then return { name, kind, verdict := "axiom", reason := "", children := #[] }
    if let some head := e.getAppFn.constName? then
      if ← hasNoDefinition head then return { name, kind, verdict := "unverified", reason := "定義が無い", children := #[] }
    return { name, kind, verdict := "unverified", reason, children := #[] }

def combine (children : Array Node) : String :=
  if children.any (·.verdict == "false") then "false"
  else if children.any (·.verdict == "unverified") then "unverified"
  else "true"

/-- 名前が C と数字か（C3 など）。 -/
def isClaimName (name : Name) : Bool :=
  match name with
  | .str _ s => match s.toList with
    | 'C' :: digits => !digits.isEmpty && digits.all Char.isDigit
    | _ => false
  | _ => false

/-- Lean の標準ライブラリ（Init、Std、Lean、Mathlib）の記号か。 -/
def isLibraryConstant (name : Name) : MetaM Bool := do
  let env ← getEnv
  let some index := env.getModuleIdxFor? name | return false
  return [`Init, `Std, `Lean, `Mathlib].contains env.header.moduleNames[index.toNat]!.getRoot

/-- 展開して分ける節か。ターゲット主張のファイルの C と T、commit の条件（CommitCondition）。 -/
def nodeKind (name : Name) : MetaM (Option String) := do
  let env ← getEnv
  if let some index := env.getModuleIdxFor? name then
    if env.header.moduleNames[index.toNat]! ∈ [`TargetClaims, `PaperClaims] then
      return some (if isClaimName name then "C" else "T")
  return if name == ``MlReliabilityConditions.CommitCondition then some "R" else none

/-- e の木の判定。 -/
unsafe def judge (e : Expr) : MetaM Node := do
  let some head := e.getAppFn.constName? | judgeLeaf (toString (← ppExpr e)) "math" e
  if ← isLibraryConstant head then
    return ← judgeLeaf (toString (← ppExpr e)) "math" e
  let name := shortName head
  let some body ← unfold? e | judgeLeaf name ((← nodeKind head).getD "R") e
  match ← nodeKind head with
  | some "C" =>
    -- C は、信頼性条件の定義に引数を渡したもの。定義を開いて、その項を子にする
    let definition := (body.getAppFn.constName?.map shortName).getD ""
    let started ← IO.monoMsNow
    let some inner ← unfold? body | judgeLeaf name "C" e
    let children ← (conjuncts inner).toArray.mapM judge
    return { name, kind := "C", verdict := combine children, reason := "", children, definition,
             milliseconds := some ((← IO.monoMsNow) - started) }
  | some kind =>
    let parts := conjuncts body
    -- 「かつ」でない T（値の比較など）は、それ自体を計算する
    if parts.length == 1 && kind == "T" && (← nodeKind' parts.head!).isNone then
      return ← judgeLeaf name "T" body
    let children ← parts.toArray.mapM judge
    return { name, kind, verdict := combine children, reason := "", children }
  | none => judgeLeaf name "R" e
where
  nodeKind' (e : Expr) : MetaM (Option String) := do
    let some head := e.getAppFn.constName? | return none
    nodeKind head

/-- `#loadRecord "<path>"` は、記録のファイル（values.json）を読んで Record にし、Values.record の値にする。 -/
elab "#loadRecord " path:str : command => liftTermElabM do
  let json ← match Json.parse (← IO.FS.readFile path.getString) with
    | .ok json => pure json
    | .error error => throwError "記録のファイルを JSON として読めない: {error}"
  match (fromJson? json : Except String MlReliabilityConditions.Record) with
  | .ok record => loadedRecord.set (some record)
  | .error error => throwError "記録のファイルを Record として読めない: {error}"

elab "#judge " term:term : command => liftTermElabM do
  let e ← instantiateMVars (← Term.elabTerm term (some (mkSort .zero)))
  let node ← unsafe judge e
  IO.println (node.toJson.compress)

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

end Judge

namespace Values

/-- 記録。`#loadRecord` が記録のファイル（values.json）から読んだ値。 -/
def record : MlReliabilityConditions.Record := Judge.readRecord ()

end Values
