import Lean
import MlReliabilityConditions
/-! ターゲット主張の木を、定理にする。真偽は、Lean の中核が確かめた定理から出す。

- `#recordTerm "<フォルダ>"` は、記録を、中核が読める項（定義 Values.record）にする。行の並びと、記録の欄の長い並びは、小分けの定数に分けて足す。
  フォルダは、記録の側（observation_and_record/record/record_files_for_lean.py）が、記録のファイル（values.json）から書く。
- `#proveCombined e x y` は、行の並び e が x と y を合わせたものであることを、小分けごとに中核の計算で確かめ、定理にする。
- `#proveTree "<書く先>" [与えた定理] T0 Values.record` は、T0 の木をたどり、節ごとに定理を足す。結果の木を JSON で、書く先のファイルに書く。
  - ターゲット主張のファイル（モジュール TargetClaims と、論文の主張の PaperClaims）の定義のうち、名前が c と数字のもの（c3 など）は C、ほかは T。
    C は、ML研究の信頼性条件の定義（C_…）に、この研究の引数を渡した命題。定義を開いて、その「かつ」の項（R）を子にする。
    T は、展開して、いちばん外の形（「かつ」「または」「ならば」「でない」）の項に分ける。項が名前の無い式でも、その形なら、同じように分ける（math）。
    commit の条件（CommitCondition）も、展開して「かつ」の項に分ける。それ以外の項は、信頼性条件の行（R）か、論理・数学の式（math。名前は式そのもの）。
  - 末端の節: 公理 A1〜A3 の文から作る証明か、公理として置いた信頼性条件の文か、決定手続きの計算（計算は中核がする）。偽なら、否定の定理を足す。
  - 途中の節: 子の定理と否定の定理から、形ごとに、定理か否定の定理を組む。「かつ」は、偽の子が 1 つあれば偽、すべて真なら真。「または」は、真の子が 1 つあれば真、すべて偽なら偽。
    「ならば」は、後ろが真か前が偽なら真、前が真で後ろが偽なら偽。「でない」は、子が偽なら真、子が真なら偽。どれでも決まらなければ、定理にしない（未証明の子に頼る）。
  - 判定の言葉: 定理は true（公理 A1〜A3 の文か、公理として置いた信頼性条件の文から作ったものは axiom）、否定の定理は false、定理にならなかった節は unverified（未検証）。
- 未検証にする節:
  - 命題か、その定理が、sorry か、頼ってよい公理（Lean の標準の 3 つ、公理 A1〜A3 の文、公理として置いた信頼性条件の文）のほかの axiom に頼る節。
  - 証明が sorry の定理 <節の名前>.proof が置かれた節（命題はあるが、証明が置かれていない節 = 予想）。下の節は開かない。
  - 中核が真とも偽とも計算できない節（定義の無い記号、決定手続きが無い、計算が上限を超えた）。
  ここが作るのは証明の項だけで、正しいかは、定理を足すときに中核が確かめる。 -/

open Lean Meta Elab Command
open MlReliabilityConditions (Row Record SameRows TrainingCheck AgentLogCheck A_AtMost valuesAt)

namespace ProveTree

/-! ## 中核が計算する式 -/

/-- xs と ys を、ハッシュの小さい順に合わせたものは、es とハッシュの並びが等しい（同じ値なら xs が先）。 -/
def mergedEquals : ℕ → List Row → List Row → List Row → Bool
  | fuel + 1, x :: xs, y :: ys, e :: es =>
    bif Nat.ble x.hash y.hash then Nat.beq x.hash e.hash && mergedEquals fuel xs (y :: ys) es
    else Nat.beq y.hash e.hash && mergedEquals fuel (x :: xs) ys es
  | fuel + 1, x :: xs, [], e :: es => Nat.beq x.hash e.hash && mergedEquals fuel xs [] es
  | fuel + 1, [], y :: ys, e :: es => Nat.beq y.hash e.hash && mergedEquals fuel [] ys es
  | _, [], [], [] => true
  | _, _, _, _ => false

/-! ## 一般の定理（値によらない） -/

/-- es は、xs と ys を合わせた行の集まりである：ハッシュについてのどんな条件でも、当てはまる行の数は xs と ys の合計になる。 -/
def Combined (xs ys es : List Row) : Prop :=
  ∀ q : ℕ → Bool, es.countP (fun r => q r.hash) = xs.countP (fun r => q r.hash) + ys.countP (fun r => q r.hash)

theorem countP_of_mergedEquals (q : ℕ → Bool) :
    ∀ (fuel : ℕ) (xs ys es : List Row), mergedEquals fuel xs ys es = true →
      es.countP (fun r => q r.hash) = xs.countP (fun r => q r.hash) + ys.countP (fun r => q r.hash) := by
  intro fuel
  induction fuel with
  | zero =>
    intro xs ys es h
    cases xs <;> cases ys <;> cases es <;>
      first
        | (simp [mergedEquals] at h ⊢; done)
        | (rw [mergedEquals.eq_def] at h; simp at h ⊢)
  | succ fuel ih =>
    intro xs ys es h
    cases es with
    | nil =>
      cases xs <;> cases ys <;>
        first
          | (simp [mergedEquals] at h ⊢; done)
          | (rw [mergedEquals.eq_def] at h; simp at h ⊢)
    | cons e es =>
      cases xs with
      | nil =>
        cases ys with
        | nil =>
          first
            | (simp [mergedEquals] at h; done)
            | (rw [mergedEquals.eq_def] at h; simp at h)
        | cons y ys =>
          simp only [mergedEquals, Bool.and_eq_true] at h
          have hy : y.hash = e.hash := Nat.eq_of_beq_eq_true h.1
          have step := ih [] ys es h.2
          simp only [List.countP_cons, List.countP_nil, hy] at step ⊢
          omega
      | cons x xs =>
        cases ys with
        | nil =>
          simp only [mergedEquals, Bool.and_eq_true] at h
          have hx : x.hash = e.hash := Nat.eq_of_beq_eq_true h.1
          have step := ih xs [] es h.2
          simp only [List.countP_cons, List.countP_nil, hx] at step ⊢
          omega
        | cons y ys =>
          simp only [mergedEquals] at h
          cases hle : Nat.ble x.hash y.hash with
          | true =>
            first
              | simp only [hle, cond_true, Bool.and_eq_true] at h
              | (rw [hle] at h; simp only [cond, Bool.and_eq_true] at h)
            have hx : x.hash = e.hash := Nat.eq_of_beq_eq_true h.1
            have step := ih xs (y :: ys) es h.2
            simp only [List.countP_cons, hx] at step ⊢
            omega
          | false =>
            first
              | simp only [hle, cond_false, Bool.and_eq_true] at h
              | (rw [hle] at h; simp only [cond, Bool.and_eq_true] at h)
            have hy : y.hash = e.hash := Nat.eq_of_beq_eq_true h.1
            have step := ih (x :: xs) ys es h.2
            simp only [List.countP_cons, hy] at step ⊢
            omega

/-- 合わせたものが等しければ、合わせた行の集まりである。 -/
theorem Combined.of_mergedEquals (fuel : ℕ) (xs ys es : List Row) (h : mergedEquals fuel xs ys es = true) :
    Combined xs ys es :=
  fun q => countP_of_mergedEquals q fuel xs ys es h

theorem Combined.nil : Combined [] [] [] := by
  intro q
  first | rfl | simp

/-- 小分けごとに合わせた行の集まりなら、つないだものも合わせた行の集まりである。 -/
theorem Combined.append {xs ys es xs' ys' es' : List Row} (h : Combined xs ys es) (h' : Combined xs' ys' es') :
    Combined (List.append xs xs') (List.append ys ys') (List.append es es') := by
  intro q
  have a := h q
  have b := h' q
  have appended (p : Row → Bool) (l l' : List Row) : List.countP p (List.append l l') = List.countP p l + List.countP p l' :=
    List.countP_append ..
  simp only [appended]
  omega

/-- 合わせた行の集まりなら、SameRows である。 -/
theorem Combined.sameRows {xs ys es : List Row} (h : Combined xs ys es) : SameRows es (xs ++ ys) := by
  unfold SameRows
  intro u _
  have count := h fun n => decide (A_AtMost u.hash n ∧ A_AtMost n u.hash)
  rw [List.countP_append]
  exact ⟨Nat.le_of_eq count, Nat.le_of_eq count.symm⟩

/-- 鍵 2 つの行は、鍵 1 つずつの行をつないだものである。 -/
theorem rowsOfKeys_pair (record : Record) (k₁ k₂ : String) :
    record.rowsOfKeys [k₁, k₂] = record.rowsOfKeys [k₁] ++ record.rowsOfKeys [k₂] := by
  first
    | simp only [Record.rowsOfKeys, List.flatMap_cons, List.flatMap_nil, List.append_nil]
    | simp [Record.rowsOfKeys]

/-- 鍵 k を引いた先頭が r なら、鍵 k の行は r である。 -/
theorem rowsOfKeys_single (record : Record) (k : String) (r : List Row) (rest : List (List Row))
    (h : valuesAt record.rows k = r :: rest) : record.rowsOfKeys [k] = r := by
  first
    | simp only [Record.rowsOfKeys, List.flatMap_cons, List.flatMap_nil, List.append_nil, h]
    | simp [Record.rowsOfKeys, h]

/-- 文字列の中の数字の並びを、順に数として読む。 -/
def numbersIn (text : String) : List Nat := Id.run do
  let mut result : Array Nat := #[]
  let mut current : Option Nat := none
  for c in text.toList do
    if c.isDigit then
      current := some (current.getD 0 * 10 + (c.toNat - '0'.toNat))
    else if let some v := current then
      result := result.push v
      current := none
  if let some v := current then
    result := result.push v
  return result.toList

/-- バイト列の [start, stop) を、上の桁から 1 バイトずつ読んだ数。 -/
def fewBytes (bytes : ByteArray) (start stop : Nat) : Nat := Id.run do
  let mut value : Nat := 0
  for i in [start:stop] do
    value := value <<< 8 ||| (bytes.get! i).toNat
  return value

/-- バイト列の [start, stop) を、上の桁から読んだ数（半分ずつ読んで合わせる）。 -/
partial def natOfBytes (bytes : ByteArray) (start stop : Nat) : Nat :=
  if stop ≤ start + 8 then
    fewBytes bytes start stop
  else
    let mid := (start + stop) / 2
    natOfBytes bytes start mid <<< (8 * (stop - mid)) ||| natOfBytes bytes mid stop

/-- /proc/self/status の欄（kB）を MB で。 -/
def statusMB (field : String) : IO Nat := do
  let text ← IO.FS.readFile "/proc/self/status"
  for line in text.splitOn "\n" do
    if line.startsWith field then
      return (String.ofList (line.toList.filter Char.isDigit)).toNat! / 1024
  return 0

/-- 経過の 1 行を標準エラーに出す。Lean を -DstderrAsMessages=false で動かすと、コマンドの終わりを待たずにログに出る。 -/
def say (line : String) : IO Unit := do
  IO.eprintln line
  (← IO.getStderr).flush

/-- 定義を足して、すぐコンパイルする。記録を、コンパイルしたコードで計算する（native_decide）ため。 -/
def addCompiled (decl : Declaration) : CoreM Unit :=
  withOptions (fun o => Compiler.compiler.postponeCompile.set (Elab.async.set o false) false) do
    addAndCompile decl

/-- 行の並びの定数 name の、k 番目の小分けの名前。 -/
def blockName (name : Name) (k : Nat) : Name := Name.mkNum (Name.mkStr name "block") k

/-- 行の並びの定数 name の、小分けの数。 -/
def blockCount (env : Environment) (name : Name) : Nat := Id.run do
  let mut count := 0
  while env.contains (blockName name count) do
    count := count + 1
  return count

/-- 小分けの定数の値（cons の並び）の、行の数。 -/
partial def consCount (value : Expr) (count : Nat := 0) : Nat :=
  if value.isAppOfArity ``List.cons 3 then consCount value.appArg! (count + 1) else count

def listType (type : Expr) : Expr := mkApp (mkConst ``List [Level.zero]) type

def listOf (type : Expr) (items : List Expr) : Expr :=
  items.foldr (fun item tail => mkApp3 (mkConst ``List.cons [Level.zero]) type item tail) (mkApp (mkConst ``List.nil [Level.zero]) type)

/-- 並び items を、sizes ごとの小分けの定数 name.block.k と、それらを順につないだ定数 name として足す。 -/
def addChunked (name : Name) (type : Expr) (items : Array Expr) (sizes : Array Nat) : CoreM Unit := do
  let mut starts : Array Nat := #[0]
  for size in sizes do
    starts := starts.push (starts.back! + size)
  let mut whole := mkApp (mkConst ``List.nil [Level.zero]) type
  for back in [0:sizes.size] do
    let k := sizes.size - 1 - back
    let block := listOf type ((List.range sizes[k]!).map fun j => items[starts[k]! + j]!)
    addCompiled (.defnDecl { name := blockName name k, levelParams := [], type := listType type, value := block, hints := .abbrev, safety := .safe })
    whole := mkApp3 (mkConst ``List.append [Level.zero]) type (mkConst (blockName name k)) whole
  addCompiled (.defnDecl { name, levelParams := [], type := listType type, value := whole, hints := .abbrev, safety := .safe })

/-- count 個を 1,000 個ずつに分けたときの、小分けごとの数。 -/
def thousands (count : Nat) : Array Nat :=
  (Array.range ((count + 999) / 1000)).map fun k => min 1000 (count - k * 1000)

/-- 並びの項（cons と nil だけ）の、要素の型と、要素の項。その形でなければ none。 -/
def listItems? (value : Expr) : Option (Expr × Array Expr) := Id.run do
  let mut items := #[]
  let mut rest := value
  while rest.isAppOfArity ``List.cons 3 do
    items := items.push rest.appFn!.appArg!
    rest := rest.appArg!
  if rest.isAppOfArity ``List.nil 1 then return some (rest.appArg!, items) else return none

/-- 構造体 struct の値の項 e の欄のうち、1,000 個を超える並びを、小分けの定数 Values.<欄の名前> に替えたもの。
長い並びを 1 つの項のまま置くと、項の入れ子が深くなり、記録の大きさによって扱えなくなる。 -/
def chunkLongFields (e : Expr) (struct : Name) : CoreM Expr := do
  let fields := getStructureFields (← getEnv) struct
  unless e.isAppOfArity (struct ++ `mk) fields.size do
    throwError "{struct} の値の項が、コンストラクタに欄の値を渡した形でない: 先頭 {e.getAppFn}、引数 {e.getAppNumArgs} 個"
  let mut arguments := e.getAppArgs
  for i in [0:fields.size] do
    if let some (type, items) := listItems? arguments[i]! then
      if items.size > 1000 then
        let name := `Values ++ fields[i]!
        addChunked name type items (thousands items.size)
        arguments := arguments.set! i (mkConst name)
  return mkAppN e.getAppFn arguments

/-- ファイルの行を読み、行の並びの定数 name として足す。行の数を返す。
path.bin は 1 行 36 バイト（ハッシュ 32 バイト、位置 4 バイト）、path.sizes は小分けごとの行の数。 -/
def loadRows (name : Name) (path : String) : CoreM Nat := do
  let bytes ← IO.FS.readBinFile (path ++ ".bin")
  let sizes := (numbersIn (← IO.FS.readFile (path ++ ".sizes"))).toArray
  unless sizes.foldl (· + ·) 0 * 36 == bytes.size do
    throwError "{path}: 小分けの行の数の合計が、ファイルの行の数と合わない"
  let rows := (Array.range (bytes.size / 36)).map fun i =>
    mkApp2 (mkConst ``MlReliabilityConditions.Row.mk) (mkRawNatLit (natOfBytes bytes (i * 36) (i * 36 + 32))) (mkRawNatLit (natOfBytes bytes (i * 36 + 32) (i * 36 + 36)))
  addChunked name (mkConst ``MlReliabilityConditions.Row) rows sizes
  return rows.size

/-- 構造体 struct の値の項 e（コンストラクタに欄の値を渡したもの）の、欄 field を value に替えたもの。 -/
def setField (e : Expr) (struct field : Name) (value : Expr) : CoreM Expr := do
  let fields := getStructureFields (← getEnv) struct
  let mut index := fields.size
  for i in [0:fields.size] do
    if fields[i]! == field then index := i
  unless index < fields.size && e.isAppOfArity (struct ++ `mk) fields.size do
    throwError "{struct} の値の項が、コンストラクタに欄の値を渡した形でない（欄 {field}）: 先頭 {e.getAppFn}、引数 {e.getAppNumArgs} 個"
  return mkAppN e.getAppFn (e.getAppArgs.set! index value)

/-- `#recordTerm "<folder>"` は、folder の記録（record.json と、行のファイル）を読み、記録を定義 Values.record にする。
行の並び（値の鍵ごとの行 Values.rows<記録の rows の中の番号>、学習の呼び出しのエポックの行 Values.check<c>epoch<e>）と、
ブラックリストと照合した行のハッシュ（Values.checkedRowHashes）と、記録の欄のうち 1,000 個を超える並び（Values.<欄の名前>。呼び出しなら Values.calls）は、
小分けの定数にする。学習の呼び出しは Values.check<c>。 -/
elab "#recordTerm " folder:str : command => liftCoreM do
  let dir := folder.getString
  let json ← match Json.parse (← IO.FS.readFile s!"{dir}/record.json") with
    | .ok json => pure json
    | .error error => throwError "記録のファイルを JSON として読めない: {error}"
  let record : Record ← match (fromJson? json : Except String Record) with
    | .ok record => pure record
    | .error error => throwError "記録のファイルを Record として読めない: {error}"
  let string := mkConst ``String
  let rowList := listType (mkConst ``MlReliabilityConditions.Row)
  let mut rowCount := 0
  -- 値の鍵ごとの行
  let mut pairs : Array Expr := #[]
  for (key, _) in record.rows do
    let name := Name.mkStr `Values s!"rows{pairs.size}"
    rowCount := rowCount + (← loadRows name s!"{dir}/rows{pairs.size}")
    pairs := pairs.push (mkApp4 (mkConst ``Prod.mk [Level.zero, Level.zero]) string rowList (mkStrLit key) (mkConst name))
  -- 学習の呼び出しと、そのエポックの行
  let mut checks : Array Expr := #[]
  let mut c := 0
  for check in record.trainingChecks do
    let mut epochs : Array Expr := #[]
    for e in [0:check.epochRows.length] do
      let name := Name.mkStr `Values s!"check{c}epoch{e}"
      rowCount := rowCount + (← loadRows name s!"{dir}/check{c}epoch{e}")
      epochs := epochs.push (mkConst name)
    let value ← setField (toExpr { check with epochRows := [] }) ``MlReliabilityConditions.TrainingCheck `epochRows (listOf rowList epochs.toList)
    let name := Name.mkStr `Values s!"check{c}"
    addCompiled (.defnDecl { name, levelParams := [], type := mkConst ``MlReliabilityConditions.TrainingCheck, value, hints := .abbrev, safety := .safe })
    checks := checks.push (mkConst name)
    c := c + 1
  -- ブラックリストと照合した行のハッシュ（1,000 個ずつ）
  let hashes := record.agentLog.checkedRowHashes.toArray.map mkStrLit
  addChunked `Values.checkedRowHashes string hashes (thousands hashes.size)
  let agentLog ← setField (toExpr { record.agentLog with checkedRowHashes := [] }) ``MlReliabilityConditions.AgentLogCheck `checkedRowHashes (mkConst `Values.checkedRowHashes)
  -- 記録
  let stripped : Record := { record with rows := [], trainingChecks := [], agentLog := { record.agentLog with checkedRowHashes := [] } }
  let mut value := toExpr stripped
  value ← setField value ``MlReliabilityConditions.Record `rows (listOf (mkApp2 (mkConst ``Prod [Level.zero, Level.zero]) string rowList) pairs.toList)
  value ← setField value ``MlReliabilityConditions.Record `trainingChecks (listOf (mkConst ``MlReliabilityConditions.TrainingCheck) checks.toList)
  value ← setField value ``MlReliabilityConditions.Record `agentLog agentLog
  value ← chunkLongFields value ``MlReliabilityConditions.Record
  addCompiled (.defnDecl { name := `Values.record, levelParams := [], type := mkConst ``MlReliabilityConditions.Record, value, hints := .abbrev, safety := .safe })
  say s!"記録を項にした: 行 {rowCount} 個、値の鍵 {pairs.size} 個、学習の呼び出し {checks.size} 個、照合した行のハッシュ {hashes.size} 個"

/-- 小分けごとに定理 e.merged.k（mergedEquals … = true。証明は Eq.refl true で、計算は中核がする）を足し、
それらを Combined.append でつないで、定理 e.combined : Combined x y e を足す。 -/
elab "#proveCombined " e:ident x:ident y:ident : command => do
  let eName := e.getId
  let xName := x.getId
  let yName := y.getId
  liftCoreM do
    let blocks := blockCount (← getEnv) eName
    unless blocks > 0 && blockCount (← getEnv) xName == blocks && blockCount (← getEnv) yName == blocks do
      throwError "{eName}: 小分けの数が合わない"
    let rowType := mkConst ``MlReliabilityConditions.Row
    let append (head tail : Expr) : Expr := mkApp3 (mkConst ``List.append [Level.zero]) rowType head tail
    let mut xs := mkApp (mkConst ``List.nil [Level.zero]) rowType
    let mut ys := xs
    let mut es := xs
    let mut proof := mkConst ``Combined.nil
    let mut total := 0
    let mut slowest := 0
    for back in [0:blocks] do
      let k := blocks - 1 - back
      let xk := mkConst (blockName xName k)
      let yk := mkConst (blockName yName k)
      let ek := mkConst (blockName eName k)
      let fuel := mkRawNatLit (consCount (← getConstInfo (blockName eName k)).value!)
      let mergedName := Name.mkNum (Name.mkStr eName "merged") k
      let started ← IO.monoMsNow
      addDecl (.thmDecl {
        name := mergedName, levelParams := [],
        type := mkApp3 (mkConst ``Eq [Level.one]) (mkConst ``Bool) (mkApp4 (mkConst ``mergedEquals) fuel xk yk ek) (mkConst ``Bool.true),
        value := mkApp2 (mkConst ``Eq.refl [Level.one]) (mkConst ``Bool) (mkConst ``Bool.true) })
      let ms := (← IO.monoMsNow) - started
      total := total + ms
      slowest := max slowest ms
      proof := mkApp8 (mkConst ``Combined.append) xk yk ek xs ys es
        (mkApp5 (mkConst ``Combined.of_mergedEquals) fuel xk yk ek (mkConst mergedName)) proof
      xs := append xk xs
      ys := append yk ys
      es := append ek es
    let started ← IO.monoMsNow
    addDecl (.thmDecl {
      name := Name.mkStr eName "combined", levelParams := [],
      type := mkApp3 (mkConst ``Combined) (mkConst xName) (mkConst yName) (mkConst eName), value := proof })
    say s!"{eName}: 小分け {blocks} 個、中核の確かめ 合計 {total} ms（最長 {slowest} ms）、つなぐ定理 {(← IO.monoMsNow) - started} ms、メモリ {← statusMB "VmRSS"} MB（最大 {← statusMB "VmHWM"} MB）"

/-- ゴール `a = b` に `Eq.refl a` を渡す。a と b が等しいかは、定理を足すときに中核が確かめる。 -/
elab "kernel_rfl" : tactic => do
  let goal ← Tactic.getMainGoal
  let some (type, lhs, _) := (← instantiateMVars (← goal.getType)).eq? | throwError "等式ではない"
  goal.assign (mkApp2 (mkConst ``Eq.refl [← Meta.getLevel type]) type lhs)
  Tactic.replaceMainGoal []

/-! ## 木を定理にする所 -/

partial def conjuncts (e : Expr) : List Expr :=
  match e.getAppFnArgs with
  | (``And, #[a, b]) => conjuncts a ++ conjuncts b
  | _ => [e]

partial def disjuncts (e : Expr) : List Expr :=
  match e.getAppFnArgs with
  | (``Or, #[a, b]) => disjuncts a ++ disjuncts b
  | _ => [e]

/-- 命題 e の、いちばん外の形（and、or、implies、not）と、その項。どの形でもなければ、and と、e だけ。 -/
def operands (e : Expr) : MetaM (String × List Expr) := do
  match e.getAppFnArgs with
  | (``And, #[_, _]) => return ("and", conjuncts e)
  | (``Or, #[_, _]) => return ("or", disjuncts e)
  | (``Not, #[a]) => return ("not", [a])
  | _ =>
    if let .forallE _ a b _ := e then
      if !b.hasLooseBVars && (← isProp a) then return ("implies", [a, b])
    return ("and", [e])

def shortName (name : Name) : String :=
  (name.replacePrefix `MlReliabilityConditions .anonymous).toString

/-- 定義を 1 段展開した本体。定義でなければ none。 -/
def unfold? (e : Expr) : MetaM (Option Expr) := do
  match ← unfoldDefinition? e with
  | some body => return some body.headBeta
  | none => return none

/-- 「かつ」の項のうち、実装の条件（Specification.implemented）を、宣言した実装のファイルの言語（.rs なら Rust）の側の条件に置き換える。
置き換える前と同じ命題であることは、木の定理を足すときに、中核が確かめる。 -/
partial def openImplemented (e : Expr) : MetaM Expr := do
  match e.getAppFnArgs with
  | (``And, #[a, b]) => return mkApp2 (mkConst ``And) (← openImplemented a) (← openImplemented b)
  | (``MlReliabilityConditions.Specification.implemented, #[_, implementation]) =>
    let some body ← unfold? e | return e
    let (``ite, #[_, _, _, proof, check]) := body.getAppFnArgs | return e
    let .lit (.strVal file) ← whnf (mkApp (mkConst ``MlReliabilityConditions.DeclaredImplementation.file) implementation) | return e
    return if file.endsWith ".rs" then proof else check
  | _ => return e

/-- 名前が c と数字か（c3 など）。定義（C_…）に、研究の値を入れた命題の名前。 -/
def isClaimName (name : Name) : Bool :=
  match name with
  | .str _ s => match s.toList with
    | 'c' :: digits => !digits.isEmpty && digits.all Char.isDigit
    | _ => false
  | _ => false

/-- Lean の標準ライブラリ（Init、Std、Lean、Mathlib）の記号か。 -/
def isLibraryConstant (name : Name) : MetaM Bool := do
  let env ← getEnv
  let some index := env.getModuleIdxFor? name | return false
  return [`Init, `Std, `Lean, `Mathlib].contains env.header.moduleNames[index.toNat]!.getRoot

/-- 展開して分ける節か。ターゲット主張のファイルの c と T、commit の条件（CommitCondition）。 -/
def nodeKind (name : Name) : MetaM (Option String) := do
  let env ← getEnv
  if let some index := env.getModuleIdxFor? name then
    if env.header.moduleNames[index.toNat]! ∈ [`TargetClaims, `PaperClaims] then
      return some (if isClaimName name then "C" else "T")
  return if name == `MlReliabilityConditions.CommitCondition then some "R" else none

/-- e の先頭の記号が、展開して分ける節か。 -/
def headKind (e : Expr) : MetaM (Option String) := do
  let some head := e.getAppFn.constName? | return none
  nodeKind head

/-- 節 head に、証明が sorry の定理 head.proof（文は「どの記録でも、head 記録」）が置かれていれば、その名前。
命題はあるが、証明が置かれていない節（予想）で、定理にしない。 -/
def sorryProof? (head : Name) : MetaM (Option Name) := do
  let marker := Name.mkStr head "proof"
  let some (.thmInfo info) := (← getEnv).find? marker | return none
  unless info.type.getForallBody.getAppFn.constName? == some head do return none
  return if (← collectAxioms marker).contains ``sorryAx then some marker else none

/-- 節の結果。proved は命題の証明、refuted は命題の否定の証明（どちらも、足した定理の名前）。 -/
inductive Outcome where
  | proved (proof : Expr)
  | refuted (proof : Expr)
  | unproved (reason : String)
  deriving Inhabited

def Outcome.word : Outcome → String
  | .proved _ => "定理"
  | .refuted _ => "否定の定理"
  | .unproved _ => "未証明"

/-- 木の節の数（定理、否定の定理、未証明）。 -/
structure Counts where
  proved : Nat := 0
  refuted : Nat := 0
  unproved : Nat := 0
  deriving Inhabited

def Counts.add (a b : Counts) : Counts :=
  { proved := a.proved + b.proved, refuted := a.refuted + b.refuted, unproved := a.unproved + b.unproved }

def Counts.of : Outcome → Counts
  | .proved _ => { proved := 1 }
  | .refuted _ => { refuted := 1 }
  | .unproved _ => { unproved := 1 }

/-- 節の結果（judgement.json の 1 つの節）。 -/
structure Report where
  name : String
  kind : String
  /-- 定理は true（公理の文から作ったものは axiom）、否定の定理は false、定理にならなかった節は unverified -/
  verdict : String
  reason : String := ""
  /-- C が引数を渡した、信頼性条件の定義の名前（C のほかは空） -/
  definition : String := ""
  /-- 定理の作り方（未証明は空） -/
  way : String := ""
  /-- 足した定理の名前（未証明は空） -/
  theoremName : String := ""
  /-- 節に添えるもの（見出しと文。定義 <信頼性条件>.shown の値） -/
  shown : List (String × String) := []
  /-- 子をつなぐ形（and、or、implies、not）。末端の節は空 -/
  operator : String := ""
  children : Array Report := #[]

instance : Inhabited Report := ⟨{ name := "", kind := "", verdict := "" }⟩

partial def Report.toJson (report : Report) : Json :=
  let fields : List (String × Json) := [("name", report.name), ("kind", report.kind), ("verdict", report.verdict), ("reason", report.reason), ("definition", report.definition),
               ("counterexamples", Json.arr #[]), ("way", report.way), ("theorem", report.theoremName), ("operator", report.operator),
               ("children", Json.arr (report.children.map Report.toJson))]
  let shown : List (String × Json) := if report.shown.isEmpty then [] else [("shown", Lean.toJson report.shown)]
  Json.mkObj (fields ++ shown)

/-- 結果の、判定の言葉と、足した定理の名前。 -/
def Outcome.verdict (outcome : Outcome) (way : String) : String :=
  match outcome with
  | .proved _ => if way == "公理 A1〜A3 の文" || way == "公理として置いた信頼性条件" then "axiom" else "true"
  | .refuted _ => "false"
  | .unproved _ => "unverified"

def Outcome.theoremName : Outcome → String
  | .proved proof | .refuted proof => (proof.getAppFn.constName?.map toString).getD ""
  | .unproved _ => ""

structure Prover where
  /-- 済んだ命題と、その結果、その下の節の数、その節の結果の木 -/
  finished : Array (Expr × Outcome × Counts × Report) := #[]
  /-- 与えた定理（命題、証明） -/
  given : Array (Expr × Expr) := #[]
  /-- 名前に付ける番号 -/
  counter : Nat := 0
  /-- 証明の作り方ごとの、足した定理の数 -/
  ways : Array (String × Nat) := #[]
  /-- 頼ってよい公理のほかの公理に届かないと分かった記号 -/
  clean : NameSet := {}
  /-- 研究と AIRAS の opaque に届かないと分かった記号 -/
  defined : NameSet := {}
  /-- この検証器が、コンパイルしたコードの計算（native_decide）から置いた公理 -/
  native : NameSet := {}
  /-- 中核の確かめがいちばん長かった節（ミリ秒、名前） -/
  slowest : Nat × String := (0, "")

abbrev ProverM := StateRefT Prover MetaM

/-- 末端の節 1 つの、中核の計算の上限（maxHeartbeats の値）。 -/
def leafHeartbeats : Nat := 1000000

def fresh : ProverM String := do
  let n := (← get).counter
  modify fun s => { s with counter := n + 1 }
  return s!"n{n}"

def tally (way : String) : ProverM Unit :=
  modify fun s =>
    if s.ways.any (·.1 == way) then { s with ways := s.ways.map fun (w, n) => if w == way then (w, n + 1) else (w, n) }
    else { s with ways := s.ways.push (way, 1) }

def shorten (text : String) (limit : Nat) : String :=
  let flat := " ".intercalate ((text.splitOn "\n").map fun line => String.ofList (line.toList.dropWhile (· == ' ')))
  if flat.length ≤ limit then flat else String.ofList (flat.toList.take limit) ++ "…"

/-- 定理を足す。正しいかは中核が確かめる（計算の上限は heartbeats）。足せなければ、中核の言い分を返す。 -/
def addTheorem (name : Name) (type value : Expr) (heartbeats : Nat) : MetaM (Option String) :=
  tryCatchRuntimeEx
    (do
      withOptions (fun options => Elab.async.set (maxHeartbeats.set options heartbeats) false) do
        addDecl (.thmDecl { name, levelParams := [], type, value })
      return none)
    (fun error => do
      return some (shorten (← error.toMessageData.toString) 240))

/-- 公理として置いた信頼性条件の文。外部サービスが返した値しか手に入らないか、外部のクレートや依存ライブラリの中身で、検証できないもの。前提（宣言した外部サービスがリストにある、クレートが Cargo.lock にある、宣言した依存ライブラリが記録と一致する）が付くものは、前提が真のときだけ使う。 -/
def placedConditionAxioms : List Name :=
  [``MlReliabilityConditions.UsesEnvironment.machineMatchesReturned.holds,
   ``MlReliabilityConditions.CallsLlm.modelsMatchReturned.holds,
   ``MlReliabilityConditions.Specification.cratesTrusted.holds,
   ``MlReliabilityConditions.UsesCode.dependenciesTrusted.holds]

/-- 頼ってよい公理: Lean の標準の 3 つ、公理 A1〜A3 の文、公理として置いた信頼性条件の文。
ほかに、この検証器が native_decide で置いた公理（Prover.native）も頼ってよいものにする（一時的。カーネルの計算に戻すまで）。 -/
def declaredAxioms : List Name :=
  [``propext, ``Classical.choice, ``Quot.sound,
   ``MlReliabilityConditions.observed, ``MlReliabilityConditions.recordedIn, ``MlReliabilityConditions.passedToLogicVerifier]
  ++ placedConditionAxioms

/-- Lean と Mathlib、Mathlib が使うライブラリの、モジュールの根。この中の定義は、たどらない。 -/
def libraryRoots : List Name :=
  [`Init, `Std, `Lean, `Mathlib, `Batteries, `Aesop, `Qq, `ProofWidgets, `Plausible, `ImportGraph, `LeanSearchClient, `Cli]

def inLibrary (env : Environment) (name : Name) : Bool :=
  match env.getModuleIdxFor? name with
  | some index => libraryRoots.contains env.header.moduleNames[index.toNat]!.getRoot
  | none => false

/-- 記号 name から届く、wanted が真の記号を、見つけたものに足す。
状態は、たどった記号と、見つけたもの。ライブラリの定義の中は、たどらない（ライブラリの記号そのものは見る）。 -/
partial def visitConstants (env : Environment) (wanted : Name → ConstantInfo → Bool) (name : Name) : StateM (NameSet × Array Name) Unit := do
  if (← get).1.contains name then return
  modify fun (seen, found) => (seen.insert name, found)
  let some info := env.find? name | return
  if wanted name info then
    modify fun (seen, found) => (seen, found.push name)
    return
  if info matches .axiomInfo _ then return
  if inLibrary env name then return
  let mut used := info.type.getUsedConstants
  match info with
  | .defnInfo v => used := used ++ v.value.getUsedConstants
  | .thmInfo v => used := used ++ v.value.getUsedConstants
  | .opaqueInfo v => used := used ++ v.value.getUsedConstants
  | .inductInfo v => used := used ++ v.ctors.toArray
  | _ => pure ()
  for constant in used do
    visitConstants env wanted constant

/-- 記号 constants のどれかから visitConstants でたどった結果。記号 seen は、済んだものとして、たどらない。 -/
def reachable (env : Environment) (wanted : Name → ConstantInfo → Bool) (constants : Array Name) (seen : NameSet) : NameSet × Array Name := Id.run do
  let mut state : NameSet × Array Name := (seen, #[])
  for constant in constants do
    let (_, next) := Id.run ((visitConstants env wanted constant).run state)
    state := next
  return state

/-- 記号 constants が頼る、sorry と、頼ってよい公理のほかの axiom。無ければ、たどった記号を、次からたどらない。 -/
def otherAxioms (constants : Array Name) : ProverM (List String) := do
  let native := (← get).native
  let other := fun name (info : ConstantInfo) => info matches .axiomInfo _ && !declaredAxioms.contains name && !native.contains name
  let (seen, found) := reachable (← getEnv) other constants (← get).clean
  if found.isEmpty then
    modify fun s => { s with clean := seen }
  return found.toList.map fun name => if name == ``sorryAx then "sorry" else s!"axiom {name}"

/-- 記号 constants が、研究か AIRAS の opaque（未決定の値、こちらから読めない値）に頼るか。無ければ、たどった記号を、次からたどらない。
ライブラリの opaque（小数の計算など）は、実際の計算が付いているので、数えない。 -/
def reliesOnOpaque (constants : Array Name) : ProverM Bool := do
  let env ← getEnv
  let undecided := fun name (info : ConstantInfo) => info matches .opaqueInfo _ && !inLibrary env name
  let (seen, found) := reachable env undecided constants (← get).defined
  if found.isEmpty then
    modify fun s => { s with defined := seen }
  return !found.isEmpty

/-- 定理が、sorry か、頼ってよい公理のほかの axiom に頼るなら、未証明にする。 -/
def trusted (outcome : Outcome) : ProverM Outcome := do
  match outcome with
  | .proved proof | .refuted proof =>
    let others ← otherAxioms proof.getUsedConstants
    if others.isEmpty then return outcome
    return .unproved s!"sorry か、宣言していない axiom に頼る: {", ".intercalate others}"
  | .unproved _ => return outcome

/-- 節の先頭の記号 head に、定理にしない理由（文字列の定義 ProveTree.LeftUnproved.<head>）が置かれていれば、その理由。
検証器が、証明を作れないと分かっている節（大きな行の並びの照合など）に置く。中核に、終わらない計算をさせないため。 -/
def leftUnproved? (e : Expr) : MetaM (Option String) := do
  let some head := e.getAppFn.constName? | return none
  let some (.defnInfo info) := (← getEnv).find? (`ProveTree.LeftUnproved ++ head) | return none
  match info.value with
  | .lit (.strVal reason) => return some reason
  | _ => return none

/-- 節 e の先頭の記号に、定義 <記号>.<field>（引数は e と同じ、値は見出しと文の並び）が置かれていれば、その値。無いか、値まで計算できなければ空。 -/
partial def attached (e : Expr) (field : String) : MetaM (List (String × String)) := do
  let some head := e.getAppFn.constName? | return []
  let env ← getEnv
  let name := Name.mkStr head field
  unless env.contains name do return []
  let literal := fun (text : Expr) => match Kernel.whnf env {} text with
    | .ok (.lit (.strVal value)) => some value
    | _ => none
  let rec items (list : Expr) : List (String × String) :=
    match Kernel.whnf env {} list with
    | .ok cons => match cons.getAppFnArgs with
      | (``List.cons, #[_, first, rest]) =>
        match literal (mkProj ``Prod 0 first), literal (mkProj ``Prod 1 first) with
        | some title, some text => (title, text) :: items rest
        | _, _ => items rest
      | _ => []
    | .error _ => []
  return items (mkAppN (mkConst name) e.getAppArgs)

def boolRefl (value : Bool) : Expr :=
  mkApp2 (mkConst ``Eq.refl [Level.one]) (mkConst ``Bool) (mkConst (if value then ``Bool.true else ``Bool.false))

def mentions (text part : String) : Bool := (text.splitOn part).length > 1

/-- 中核が計算を進められなくなった所の記号を、外から内へ並べる（再帰子の、場合分けする引数をたどる）。 -/
partial def stuckChain (env : Environment) (e : Expr) (fuel : Nat) : List String :=
  match e.getAppFn with
  | .const name _ =>
    match env.find? name with
    | some (.recInfo info) =>
      let args := e.getAppArgs
      if fuel > 0 && info.getMajorIdx < args.size then
        match Kernel.whnf env {} args[info.getMajorIdx]! with
        | .ok inner => toString name :: stuckChain env inner (fuel - 1)
        | .error _ => [toString name, "（中を計算できない）"]
      else [toString name]
    | _ => [toString name]
  | .proj struct index inner =>
    if fuel > 0 then
      match Kernel.whnf env {} inner with
      | .ok reduced => s!"{struct} の {index} 番目の欄" :: stuckChain env reduced (fuel - 1)
      | .error _ => [s!"{struct} の {index} 番目の欄"]
    else [s!"{struct} の {index} 番目の欄"]
  | other => [other.ctorName]

/-- 命題 p の決定手続き。探すときの答えの大きさの上限を、既定の 128 から 4096 に上げる。
並びの照合（List.Forall₂）を重ねた命題の決定手続きは、128 を超える。 -/
def findDecidable? (p : Expr) : MetaM (Option Expr) :=
  try some <$> synthInstance (mkApp (mkConst ``Decidable) p) (some 4096) catch _ => pure none

/-- 命題 p（定理の文は statement）を、決定手続きの計算で定理にする。計算は中核がする。
真なら定理 Proved.label、偽なら否定の定理 Refuted.label。どちらにもならなければ、その理由。 -/
def decideByKernel (label : String) (statement p : Expr) : MetaM (Option Outcome × String) := do
  let some inst ← findDecidable? p | return (none, "決定手続きが無い")
  let provedName := Name.mkStr `Proved label
  match ← addTheorem provedName statement (mkApp3 (mkConst ``of_decide_eq_true) p inst (boolRefl true)) leafHeartbeats with
  | none => return (some (.proved (mkConst provedName)), "")
  | some whyNotTrue =>
    if mentions whyNotTrue "timeout" || mentions whyNotTrue "memory" || mentions whyNotTrue "recursion" then
      return (none, s!"中核の計算が上限を超えた: {whyNotTrue}")
    let refutedName := Name.mkStr `Refuted label
    match ← addTheorem refutedName (mkApp (mkConst ``Not) statement) (mkApp3 (mkConst ``of_decide_eq_false) p inst (boolRefl false)) leafHeartbeats with
    | none => return (some (.refuted (mkConst refutedName)), "")
    | some _ =>
      let env ← getEnv
      let stuck := match Kernel.whnf env {} (mkApp2 (mkConst ``Decidable.decide) p inst) with
        | .ok reduced => " → ".intercalate (stuckChain env reduced 12)
        | .error _ => "（計算できない）"
      return (none, s!"中核が真とも偽とも計算できない。止まった所: {stuck}")

/-- 命題 p を、決定手続きをコンパイルしたコードで計算して定理にする（native_decide。補助の公理 _native.… に頼る）。
opaque に頼る命題には使わない。コンパイルしたコードは、opaque の値を仮の値（ℕ なら 0）として計算し、間違った定理を作る。 -/
def decideNatively (label : String) (statement p : Expr) : ProverM (Option Outcome) := do
  let some inst ← findDecidable? p | return none
  if ← reliesOnOpaque (p.getUsedConstants ++ inst.getUsedConstants) then return none
  let run (q i : Expr) : ProverM (Option Expr) := do
    try
      match ← nativeEqTrue `native_decide (mkApp2 (mkConst ``Decidable.decide) q i) with
      | .success prf =>
        if let .const placed _ := prf then modify fun s => { s with native := s.native.insert placed }
        return some (mkApp3 (mkConst ``of_decide_eq_true) q i prf)
      | .notTrue => return none
    catch e =>
      say s!"    （コンパイルしたコードで計算できない: {shorten (← e.toMessageData.toString) 300}）"
      return none
  if let some proof ← run p inst then
    let name := Name.mkStr `Proved label
    if (← addTheorem name statement proof leafHeartbeats).isNone then return some (.proved (mkConst name))
  let notP := mkApp (mkConst ``Not) p
  if let some proof ← run notP (mkApp2 (mkConst ``instDecidableNot) p inst) then
    let name := Name.mkStr `Refuted label
    if (← addTheorem name (mkApp (mkConst ``Not) statement) proof leafHeartbeats).isNone then return some (.refuted (mkConst name))
  return none

/-- 含意 p → q で、p の否定を中核が計算できれば、その場合でないので、定理にする。 -/
def vacuous? (label : String) (statement p : Expr) : MetaM (Option Outcome) := do
  let unfolded ← whnfR p
  let .forallE _ premise conclusion _ := unfolded | return none
  if conclusion.hasLooseBVars then return none
  let (some (.refuted notPremise), _) ← decideByKernel (label ++ "premise") premise premise | return none
  let proof := Expr.lam `h premise (mkApp4 (mkConst ``absurd [Level.zero]) premise conclusion (.bvar 0) notPremise) .default
  let name := Name.mkStr `Proved label
  match ← addTheorem name statement proof leafHeartbeats with
  | none => return some (.proved (mkConst name))
  | some _ => return none

/-- 公理 A1〜A3 の文から作る証明。本体の先頭が A1〜A3 の述語でなければ none。
「どの…でも」と含意は、仮定を受け取る関数にする。「かつ」は、項ごとに作る。 -/
partial def axiomProof? (e : Expr) : MetaM (Option Expr) := do
  let e ← whnfR e
  if e.isForall then
    return ← forallTelescope e fun xs body => do
      let some proof ← axiomProof? body | return none
      return some (← mkLambdaFVars xs proof)
  match e.getAppFnArgs with
  | (``And, #[a, b]) =>
    let some left ← axiomProof? a | return none
    let some right ← axiomProof? b | return none
    return some (mkApp4 (mkConst ``And.intro) a b left right)
  | (``MlReliabilityConditions.A_Observed, #[α, way, value]) =>
    return some (mkApp3 (mkConst ``MlReliabilityConditions.observed) α way value)
  | (``MlReliabilityConditions.A_RecordedIn, #[σ, α, store, value]) =>
    return some (mkApp4 (mkConst ``MlReliabilityConditions.recordedIn) σ α store value)
  | (``MlReliabilityConditions.A_PassedToLogicVerifier, #[α, verifier, value]) =>
    return some (mkApp3 (mkConst ``MlReliabilityConditions.passedToLogicVerifier) α verifier value)
  | _ =>
    match ← unfold? e with
    | some body => axiomProof? body
    | none => return none

/-- 末端の節を定理にする。結果と、証明の作り方。 -/
def proveLeaf (label : String) (statement p : Expr) : ProverM (Outcome × String) := do
  let others ← otherAxioms (statement.getUsedConstants ++ p.getUsedConstants)
  unless others.isEmpty do
    return (.unproved s!"sorry か、宣言していない axiom に頼る: {", ".intercalate others}", "")
  if let some reason ← leftUnproved? statement then return (.unproved reason, "")
  let reasons ← attached statement "unproved"
  unless reasons.isEmpty do
    return (.unproved ("、".intercalate (reasons.map fun (title, text) => s!"{title}: {text}")), "")
  -- 公理として置いた信頼性条件は、中核に計算させない（片方の値に定義が無く、計算は止まる）
  for name in placedConditionAxioms do
    let (arguments, _, body) ← forallMetaTelescope (← inferType (mkConst name))
    if body.getAppFn == statement.getAppFn then
      if ← withReducible (isDefEq body statement) then
        -- 外部サービスを宣言していなければ、その場合でないので、公理は使わない
        if let some outcome ← vacuous? label statement p then return (outcome, "その場合でない（前提の否定を中核が計算）")
        -- 公理の前提は、中核が計算する。真にならなければ、公理は使わない
        for argument in arguments do
          if (← instantiateMVars argument).isMVar then
            let premise ← instantiateMVars (← inferType argument)
            match ← decideByKernel (label ++ "listed") premise premise with
            | (some (.proved proof), _) => argument.mvarId!.assign proof
            | _ => return (.unproved "公理の前提（外部サービスは認めるリストにあること、クレートは Cargo.lock にあること、依存ライブラリは宣言と一致すること）が、真にならない", "")
        return (.proved (← instantiateMVars (mkAppN (mkConst name) arguments)), "公理として置いた信頼性条件")
  for (type, proof) in (← get).given do
    if type == statement then return (.proved proof, "与えた定理")
    -- 与えた定理が「どの…でも」の形なら、引数を、この節の文に合わせる
    let (arguments, _, body) ← forallMetaTelescope type
    if body.getAppFn == statement.getAppFn then
      if ← withReducible (isDefEq body statement) then
        return (.proved (← instantiateMVars (mkAppN proof arguments)), "与えた定理")
  if let some outcome ← decideNatively label statement p then return (outcome, "コンパイルしたコードの計算（native_decide）")
  let (decided, reason) ← decideByKernel label statement p
  if let some outcome := decided then return (outcome, "中核の計算")
  if let some outcome ← vacuous? label statement p then return (outcome, "その場合でない（前提の否定を中核が計算）")
  if let some proof ← axiomProof? p then
    let name := Name.mkStr `Proved label
    match ← addTheorem name statement proof leafHeartbeats with
    | none => return (.proved (mkConst name), "公理 A1〜A3 の文")
    | some whyNot => return (.unproved s!"公理の文から作った証明を、中核が通さない: {whyNot}", "")
  if let some head := p.getAppFn.constName? then
    if let some (.opaqueInfo _) := (← getEnv).find? head then return (.unproved "定義が無い", "")
  return (.unproved reason, "")

/-- 「かつ」の形 e の証明を、項ごとの証明から組み立てる（項は conjuncts と同じ順に使う）。 -/
partial def assemble (e : Expr) : StateM (List Expr) Expr := do
  match e.getAppFnArgs with
  | (``And, #[a, b]) =>
    let left ← assemble a
    let right ← assemble b
    return mkApp4 (mkConst ``And.intro) a b left right
  | _ =>
    match ← get with
    | proof :: rest =>
      set rest
      return proof
    | [] => return e

/-- 「かつ」の形 e の証明 h から、target 番目（0 から。conjuncts と同じ順）の項の証明を取り出す。 -/
partial def conjunctAt (e h : Expr) (target : Nat) : StateM Nat (Option Expr) := do
  match e.getAppFnArgs with
  | (``And, #[a, b]) =>
    if let some found ← conjunctAt a (mkApp3 (mkConst ``And.left) a b h) target then return some found
    conjunctAt b (mkApp3 (mkConst ``And.right) a b h) target
  | _ =>
    let index ← get
    set (index + 1)
    return if index == target then some h else none

/-- 「または」の形 e の証明を、target 番目（0 から。disjuncts と同じ順）の項の証明 h から作る。 -/
partial def disjunctAt (e h : Expr) (target : Nat) : StateM Nat (Option Expr) := do
  match e.getAppFnArgs with
  | (``Or, #[a, b]) =>
    if let some found ← disjunctAt a h target then return some (mkApp3 (mkConst ``Or.inl) a b found)
    return (← disjunctAt b h target).map (mkApp3 (mkConst ``Or.inr) a b ·)
  | _ =>
    let index ← get
    set (index + 1)
    return if index == target then some h else none

/-- 「または」の形 e の否定の証明を、項ごとの否定の証明から組み立てる（項は disjuncts と同じ順に使う）。 -/
partial def refuteDisjunction (e : Expr) : StateM (List Expr) Expr := do
  match e.getAppFnArgs with
  | (``Or, #[a, b]) =>
    let left ← refuteDisjunction a
    let right ← refuteDisjunction b
    return Expr.lam `h e (mkApp6 (mkConst ``Or.elim) a b (mkConst ``False) (Expr.bvar 0) left right) .default
  | _ =>
    match ← get with
    | proof :: rest =>
      set rest
      return proof
    | [] => return e

def Outcome.proof? : Outcome → Option Expr
  | .proved proof => some proof
  | _ => none

def Outcome.refutation? : Outcome → Option Expr
  | .refuted proof => some proof
  | _ => none

/-- 「かつ」の形 unfolded の証明（true と項）か、否定の証明（false と項）。偽の項が 1 つあれば偽、すべて真なら真。 -/
def combineConjunction (unfolded : Expr) (proofs refutations : List (Option Expr)) : Option (Bool × Expr) :=
  match refutations.findIdx? Option.isSome with
  | some target =>
    (Id.run ((conjunctAt unfolded (Expr.bvar 0) target).run 0)).1.map fun projection =>
      (false, Expr.lam `h unfolded (mkApp (refutations[target]!).get! projection) .default)
  | none =>
    if proofs.all Option.isSome then
      some (true, (Id.run ((assemble unfolded).run (proofs.filterMap id))).1)
    else none

/-- 「または」の形 unfolded の証明（true と項）か、否定の証明（false と項）。真の項が 1 つあれば真、すべて偽なら偽。 -/
def combineDisjunction (unfolded : Expr) (proofs refutations : List (Option Expr)) : Option (Bool × Expr) :=
  match proofs.findIdx? Option.isSome with
  | some target =>
    (Id.run ((disjunctAt unfolded (proofs[target]!).get! target).run 0)).1.map fun proof => (true, proof)
  | none =>
    if refutations.all Option.isSome then
      some (false, (Id.run ((refuteDisjunction unfolded).run (refutations.filterMap id))).1)
    else none

/-- 項の結果から、unfolded の証明（true と項）か、否定の証明（false と項）を作る。どちらも作れなければ none（未証明の項に頼る）。
implies は、後ろが真か前が偽なら真、前が真で後ろが偽なら偽。not は、項が偽なら真、項が真なら偽。 -/
def combine (operator : String) (unfolded : Expr) (outcomes : List Outcome) : Option (Bool × Expr) :=
  let proofs := outcomes.map Outcome.proof?
  let refutations := outcomes.map Outcome.refutation?
  match operator, proofs, refutations with
  | "not", [some proof], _ => some (false, Expr.lam `h unfolded (mkApp (Expr.bvar 0) proof) .default)
  | "not", _, [some refutation] => some (true, refutation)
  | "not", _, _ => none
  | "implies", [_, some proof], _ => some (true, Expr.lam `h unfolded.bindingDomain! proof .default)
  | "implies", _, [some refutation, _] =>
    some (true, Expr.lam `h unfolded.bindingDomain!
      (mkApp2 (mkConst ``False.elim [Level.zero]) unfolded.bindingBody! (mkApp refutation (Expr.bvar 0))) .default)
  | "implies", [some proof, _], [_, some refutation] =>
    some (false, Expr.lam `h unfolded (mkApp refutation (mkApp (Expr.bvar 0) proof)) .default)
  | "implies", _, _ => none
  | "or", _, _ => combineDisjunction unfolded proofs refutations
  | _, _, _ => combineConjunction unfolded proofs refutations

def indent (depth : Nat) : String := String.ofList (List.replicate (2 * depth) ' ')

def memory : IO String := do
  return s!"メモリ {← statusMB "VmRSS"} MB、最大 {← statusMB "VmHWM"} MB"

mutual
/-- 命題 e の木を定理にする。同じ命題は 1 回だけ定理にする。 -/
partial def prove (e : Expr) (depth : Nat) : ProverM (Outcome × Counts × Report) := do
  for (seen, outcome, counts, report) in (← get).finished do
    if seen == e then
      let name := match e.getAppFn.constName? with
        | some head => shortName head
        | none => "式"
      say s!"{indent depth}{name}: {outcome.word}（上で済み）"
      return (outcome, counts, report)
  let result ← proveNew e depth
  modify fun s => { s with finished := s.finished.push (e, result.1, result.2.1, result.2.2) }
  return result

partial def proveNew (e : Expr) (depth : Nat) : ProverM (Outcome × Counts × Report) := do
  -- 名前の無い式が、「かつ」「または」「ならば」「でない」の形なら、その項を子にする
  let (operator, parts) ← operands e
  if operator != "and" || parts.length > 1 then
    return ← node (toString (← ppExpr e)) "math" e e depth ""
  let some head := e.getAppFn.constName? | leaf (toString (← ppExpr e)) "math" e e depth
  if ← isLibraryConstant head then
    return ← leaf (toString (← ppExpr e)) "math" e e depth
  let name := shortName head
  if let some marker ← sorryProof? head then
    -- 命題はあるが、証明が置かれていない節（予想）。下の節は開かない
    let statement := match ← unfold? e with
      | some body => body
      | none => e
    let kind := (← nodeKind head).getD "R"
    let reason := s!"証明が置かれていない（{marker} が sorry）"
    say s!"{indent depth}{name} [{kind}] 未証明（理由: {reason}。命題: {shorten (toString (← ppExpr statement)) 420}）"
    return (.unproved reason, { unproved := 1 }, { name, kind, verdict := "unverified", reason })
  let some body ← unfold? e | leaf name ((← nodeKind head).getD "R") e e depth
  match ← nodeKind head with
  | some "C" =>
    -- C は、信頼性条件の定義に引数を渡したもの。定義を開いて、その項を子にする
    let some inner ← unfold? body | leaf name "C" e e depth
    node name "C" e (← openImplemented inner) depth ((body.getAppFn.constName?.map shortName).getD "")
  | some kind =>
    let (operator, parts) ← operands body
    -- 項に分かれない T（値の比較など）は、それ自体を計算する
    if operator == "and" && parts.length == 1 && kind == "T" && (← headKind parts.head!).isNone then
      return ← leaf name "T" e body depth
    node name kind e body depth ""
  | none => leaf name "R" e e depth

/-- 末端の節。文は statement、計算するのは p（T の本体のときだけ、文と違う）。 -/
partial def leaf (name kind : String) (statement p : Expr) (depth : Nat) : ProverM (Outcome × Counts × Report) := do
  let label ← if kind == "T" || kind == "C" then pure name else fresh
  let shown := shorten name 110
  let started ← IO.monoMsNow
  let (found, foundWay) ← proveLeaf label statement p
  let outcome ← trusted found
  let way := match outcome with
    | .unproved _ => ""
    | _ => foundWay
  let ms := (← IO.monoMsNow) - started
  if way != "" then tally way
  if ms > (← get).slowest.1 then modify fun s => { s with slowest := (ms, shown) }
  let detail := match outcome with
    | .unproved reason => s!"理由: {reason}、"
    | _ => s!"{way}、"
  say s!"{indent depth}{shown} [{kind}] {outcome.word}（{detail}{ms} ms、{← memory}）"
  let reason := match outcome with
    | .unproved reason => reason
    | _ => if way == "その場合でない（前提の否定を中核が計算）" then "その場合でない" else ""
  return (outcome, Counts.of outcome,
          { name, kind, verdict := outcome.verdict way, reason, way, theoremName := outcome.theoremName, shown := (← attached statement "shown") })

/-- 途中の節。unfolded（e を展開した形）の項を子にして、子の結果から、e の定理か、否定の定理を足す。項のつなぎ方は、unfolded のいちばん外の形。 -/
partial def node (name kind : String) (e unfolded : Expr) (depth : Nat) (definition : String) : ProverM (Outcome × Counts × Report) := do
  let (operator, parts) ← operands unfolded
  let joined := match operator with
    | "or" => "（または）"
    | "implies" => "（ならば）"
    | "not" => "（でない）"
    | _ => ""
  say s!"{indent depth}{name} [{kind}] の子{joined}:"
  let started ← IO.monoMsNow
  let mut counts : Counts := {}
  let mut reports : Array Report := #[]
  let mut outcomes : Array Outcome := #[]
  let mut unprovedCount := 0
  for part in parts do
    let (outcome, more, report) ← prove part (depth + 1)
    counts := counts.add more
    reports := reports.push report
    outcomes := outcomes.push outcome
    if let .unproved _ := outcome then unprovedCount := unprovedCount + 1
  let label ← if kind == "T" || kind == "C" then pure name else fresh
  let outcome : Outcome ← (do
    match combine operator unfolded outcomes.toList with
    | some (true, proof) =>
      let theoremName := Name.mkStr `Proved label
      match ← addTheorem theoremName e proof leafHeartbeats with
      | none => return .proved (mkConst theoremName)
      | some whyNot => return .unproved s!"子の結果から作った証明を、中核が通さない: {whyNot}"
    | some (false, proof) =>
      let theoremName := Name.mkStr `Refuted label
      match ← addTheorem theoremName (mkApp (mkConst ``Not) e) proof leafHeartbeats with
      | none => return .refuted (mkConst theoremName)
      | some whyNot => return .unproved s!"子の結果から作った否定の証明を、中核が通さない: {whyNot}"
    | none => return .unproved s!"未証明の子が {unprovedCount} 個")
  let outcome ← trusted outcome
  let way := match outcome with
    | .proved _ => if operator == "and" then "子の定理から" else "子の結果から"
    | .refuted _ => if operator == "and" then "子の否定の定理から" else "子の結果から"
    | .unproved reason => s!"理由: {reason}"
  match outcome with
  | .proved _ | .refuted _ => tally way
  | .unproved _ => pure ()
  say s!"{indent depth}{name} [{kind}] {outcome.word}（{way}、子を含めて {(← IO.monoMsNow) - started} ms、{← memory}）"
  -- 未証明の子があるだけのときは、理由を空にする（理由は、その子に書いてある）
  let reason := match outcome with
    | .unproved reason => if reason == s!"未証明の子が {unprovedCount} 個" then "" else reason
    | _ => ""
  let shownWay := match outcome with
    | .unproved _ => ""
    | _ => way
  return (outcome, counts.add (Counts.of outcome),
          { name, kind, verdict := outcome.verdict way, reason, definition, way := shownWay, theoremName := outcome.theoremName, operator, children := reports })
end

/-- `#proveTree "<書く先>" [与えた定理, …] T0 Values.record` は、T0 の木の節を、定理にし、結果の木を、書く先のファイルに書く。 -/
elab "#proveTree " path:str "[" given:ident,* "]" term:term : command => liftTermElabM do
  let e ← instantiateMVars (← Term.elabTerm term (some (mkSort .zero)))
  let mut givenTheorems : Array (Expr × Expr) := #[]
  for name in given.getElems do
    givenTheorems := givenTheorems.push ((← getConstInfo name.getId).type, mkConst name.getId)
  -- 記録の定義をコンパイルできていなければ、止める。そのまま進むと native_decide が使えず、中核の計算になって、大きな記録ではメモリが尽きる
  if let some (.defnInfo _) := (← getEnv).find? `Values.record then
    if (IR.findEnvDecl (← getEnv) `Values.record).isNone then
      throwError "記録の定義 Values.record を、コンパイルできていない"
  let started ← IO.monoMsNow
  let ((outcome, counts, report), state) ← (prove e 0).run { given := givenTheorems }
  IO.FS.writeFile path.getString report.toJson.compress
  say ""
  say s!"木の節 {counts.proved + counts.refuted + counts.unproved} 個: 定理 {counts.proved}、否定の定理 {counts.refuted}、未証明 {counts.unproved}"
  say s!"足した定理（同じ命題は 1 回）: {", ".intercalate (state.ways.toList.map fun (way, n) => s!"{way} {n}")}"
  say s!"末端の節でいちばん長かったもの: {state.slowest.2}（{state.slowest.1} ms）"
  say s!"全体 {(← IO.monoMsNow) - started} ms、{← memory}"
  say s!"根: {outcome.word}"
  match outcome with
  | .proved proof | .refuted proof =>
    if let some name := proof.getAppFn.constName? then
      say s!"根の定理 {name} が頼る公理: {(← collectAxioms name).toList}"
  | .unproved _ => pure ()

end ProveTree
