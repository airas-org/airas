import MlReliabilityConditions.LogicalPredicates
import MlReliabilityConditions.MachineTypes
import MlReliabilityConditions.LlmServices

/-! どの R も、A1〜A4 のどれか、または A から作った B（一致、未満、範囲）に、引数を渡したもの。R の説明の文は、表の「条件名（検証器、使う A か B）：検証するもの」。
小分類ごとに、まず R を、表の行と同じ順に並べ、その後に定義を置く。定義は、工程を表す文を、R の論理積としたもの。
どの定義も、先頭に commit の条件（CommitCondition）を持つ。どの定義にも入るので、共通にしている。
R は、Lean に渡された記録（record）と、文の変数の一部を受け取る。検証器が公理の行は A1〜A3、なしの行は中身の無い記号（opaque）で置く。
表で「（〜の場合）」と書いた行も、R は定義から外さない。その場合でないときは、宣言を空（none、空の並び）にし、R は真になる。 -/

namespace MlReliabilityConditions

/-! ## R の中で使う補助の定義 -/

/-- 値を引く鍵。ファイルは場所、メモリの値は中身の SHA-256。 -/
def ObservedValue.key (v : ObservedValue) : String :=
  if (fun a b => A_AtMost a b ∧ A_AtMost b a) v.location "memory" then v.checksum.getD "" else v.location

/-- 長さ 0 のバイト列の SHA-256。中身が空の値は、checksum がこれである。 -/
def emptyChecksum : String := "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"

/-- 中身が空の値か。 -/
def ObservedValue.isEmpty (d : ObservedValue) : Bool := decide (OptionMatches d.checksum (some emptyChecksum))

/-- 関数 f の呼び出し（呼んだ順）。 -/
abbrev Record.callsOf (record : Record) (f : String) : List Call := record.calls.filter fun c => decide (A_AtMost c.function f ∧ A_AtMost f c.function)

/-- 関数 f の呼び出しのうち、p に合うもの（「データ X を受け取った関数 f の呼び出し」など）。 -/
abbrev Record.callsWhere (record : Record) (f : String) (p : Call → Prop) [DecidablePred p] : List Call :=
  (record.callsOf f).filter (fun c => decide (p c))

/-- 系列（1 問の呼び出しの並び）。自分の呼び出しがある子孫のプロセスごとに、そのプロセスの呼び出しと、
親のプロセスで、そのプロセスが動いている間に始まった呼び出しを、順に並べたもの。そうしたプロセスが無ければ、記録の呼び出し全体を 1 つの系列とする。 -/
def Record.series (record : Record) : List (List Call) :=
  match record.processes.filter (fun p => p.parent.isSome && record.calls.any fun c => decide (A_AtMost c.process p.process ∧ A_AtMost p.process c.process)) with
  | [] => [record.calls]
  | children => children.map fun p =>
      record.calls.filter fun c => decide (A_AtMost c.process p.process ∧ A_AtMost p.process c.process
        ∨ (OptionMatches (some c.process) p.parent ∧ A_AtMost p.started c.order ∧ A_AtMost c.order p.ended ∧ ¬ A_AtMost p.ended c.order))

/-- 関数 f の呼び出しごとに、同じ系列で、それより前に始まった関数 g の呼び出しが返した値を並べたもの（呼び出しの順）。 -/
def Record.earlierReturnsInSeries (record : Record) (f g : String) : List (List ObservedValue) :=
  -- 系列は呼び出しごとに作り直さず、1 回だけ作る（let を展開すると元の式）
  let series := record.series
  (record.callsOf f).map fun c =>
    -- c を含む最初の系列（無ければ空）
    let first : List Call := match series.filter (fun s => decide (∃ c' ∈ s, CallMatches c c')) with
      | s :: _ => s
      | [] => []
    (first.filter fun c' => decide (A_AtMost c'.function g ∧ A_AtMost g c'.function ∧ A_AtMost c'.order c.order ∧ ¬ A_AtMost c.order c'.order)).flatMap (·.returned)

/-- 関数 f が送ったリクエスト（中継の記録）。 -/
abbrev Record.exchangesOf (record : Record) (f : String) : List Exchange := record.exchanges.filter fun e => decide (A_AtMost e.function f ∧ A_AtMost f e.function)

/-- フォルダ folder を、operation（"read" か "write"）した関数と、ファイルの数。 -/
abbrev Record.operationsOn (record : Record) (operation folder : String) : List (String × ℕ) :=
  (record.folderOperations.filter fun o => decide (A_AtMost o.operation operation ∧ A_AtMost operation o.operation ∧ A_AtMost o.folder folder ∧ A_AtMost folder o.folder)).map (fun o => (o.function, o.fileCount))

/-- 組の並び ps のうち、1 つ目が k の組の、2 つ目を並べたもの（無ければ空）。 -/
abbrev valuesAt {β : Type} (ps : List (String × β)) (k : String) : List β := (ps.filter fun p => decide (A_AtMost p.1 k ∧ A_AtMost k p.1)).map (·.2)

/-- 値の集まり ds の、行の SHA-256。 -/
abbrev Record.rowsOf (record : Record) (ds : List ObservedValue) : List Row :=
  -- 鍵ごとに、最初の行の並び（無ければ空）
  ds.flatMap fun d => match valuesAt record.rows d.key with
    | r :: _ => r
    | [] => []

/-- 値の鍵 keys の、行の SHA-256。 -/
abbrev Record.rowsOfKeys (record : Record) (keys : List String) : List Row :=
  keys.flatMap fun k => match valuesAt record.rows k with
    | r :: _ => r
    | [] => []


/-- 実装 implementation の検査の結果（検証器は、実装ごとに 1 つ作る。無ければ空）。 -/
abbrev Record.codeChecksOf (record : Record) (implementation : DeclaredImplementation) : List CodeCheck :=
  record.codeChecks.filter fun k => decide (A_AtMost k.implementation implementation.name ∧ A_AtMost implementation.name k.implementation
    ∧ A_AtMost k.specification implementation.specification ∧ A_AtMost implementation.specification k.specification)

/-- 実装 implementation の証明の検査の結果（検証器は、Rust の実装ごとに 1 つ作る。Rust の実装でなければ空）。 -/
abbrev Record.proofsOf (record : Record) (implementation : DeclaredImplementation) : List ImplementationProof :=
  record.proofs.filter fun k => decide (A_AtMost k.implementation implementation.name ∧ A_AtMost implementation.name k.implementation
    ∧ A_AtMost k.specification implementation.specification ∧ A_AtMost implementation.specification k.specification)

/-- 実装 implementation の指す仕様 S の、検査の結果。 -/
abbrev Record.specificationChecksOf (record : Record) (implementation : DeclaredImplementation) : List SpecificationCheck :=
  (record.codeChecksOf implementation).map (·.specificationCheck) ++ (record.proofsOf implementation).map (·.specificationCheck)

/-- Rust の実装 implementation の定理が頼る外部のクレート（名前と版）。 -/
abbrev Record.cratesUsedBy (record : Record) (implementation : DeclaredImplementation) : List String :=
  (record.proofsOf implementation).flatMap (·.crates)

/-- 文献 source の場所 location の記載（無ければ空）。 -/
abbrev Record.literatureEntriesOf (record : Record) (source location : String) : List LiteratureEntry :=
  record.literatureEntries.filter fun e => decide (A_AtMost e.source source ∧ A_AtMost source e.source ∧ A_AtMost e.location location ∧ A_AtMost location e.location)

/-- 場所 location の、観点 aspect の LLM as a judge の判定（無ければ空）。 -/
abbrev Record.literatureJudgementsOf (record : Record) (location aspect : String) : List LiteratureJudgement :=
  record.literatureJudgements.filter fun j => decide (A_AtMost j.location location ∧ A_AtMost location j.location ∧ A_AtMost j.aspect aspect ∧ A_AtMost aspect j.aspect)

/-- 場所 location の、観点 aspect の比較（無ければ空）。 -/
abbrev Record.literatureComparisonsOf (record : Record) (location aspect : String) : List LiteratureComparison :=
  record.literatureComparisons.filter fun k => decide (A_AtMost k.location location ∧ A_AtMost location k.location ∧ A_AtMost k.aspect aspect ∧ A_AtMost aspect k.aspect)

/-- 宣言した数（ちょうどの数）。上限を宣言したときは none。 -/
def DeclaredCount.exactly? : DeclaredCount → Option ℕ
  | .exactly n => some n
  | .atMost _ => none

/-- 宣言した上限。ちょうどの数を宣言したときは none。 -/
def DeclaredCount.atMost? : DeclaredCount → Option ℕ
  | .exactly _ => none
  | .atMost n => some n

/-- 宣言した自前の計算機の種類。外部サービスの計算機を宣言したときは none。 -/
def DeclaredMachine.own? : DeclaredMachine → Option MachineType
  | .own machineType => some machineType
  | .service _ => none

/-- 宣言した外部サービスの計算機の種類。自前の計算機を宣言したときは none。 -/
def DeclaredMachine.service? : DeclaredMachine → Option MachineType
  | .own _ => none
  | .service machineType => some machineType

/-- 宣言した計算機の種類（自前の計算機でも、外部サービスの計算機でも）。 -/
def DeclaredMachine.machineType : DeclaredMachine → MachineType
  | .own machineType => machineType
  | .service machineType => machineType

/-- 宣言した自前ホストの送り先。外部サービスを宣言したときは none。 -/
def DeclaredLlmEndpoint.selfHosted? : DeclaredLlmEndpoint → Option String
  | .selfHosted address => some address
  | .service _ => none

/-- 宣言した外部サービスの送り先。自前ホストを宣言したときは none。 -/
def DeclaredLlmEndpoint.service? : DeclaredLlmEndpoint → Option String
  | .selfHosted _ => none
  | .service address => some address

/-- 宣言した送り先（自前ホストでも、外部サービスでも）。 -/
def DeclaredLlmEndpoint.address : DeclaredLlmEndpoint → String
  | .selfHosted address => address
  | .service address => address


/-! ## 共通の信頼性条件の定義

どの小分類でも同じ文で入る行（artifact の digest、仕様 S、引数、乱数、系列、agent のログ）と、commit の条件。 -/

/-- artifact からの読み取り条件（GitHub、A4）：取得した artifact の digest は、GitHub が記録した digest と一致する。 -/
abbrev DigestMatches (record : Record) : Prop := A_AtMost record.downloadedArtifactDigest record.artifact.digest ∧ A_AtMost record.artifact.digest record.downloadedArtifactDigest

namespace Specification
/-- コードの条件（Lean、A4）：Lean に渡された、この工程の仕様 S の検査の結果（ビルドの成否、ライブラリの外で定義した宣言の集まり、ライブラリに無い名前の集まり）は、構成、インターフェース、振る舞いをすべて定義している場合の値（成功、空、空）と一致する。 -/
abbrev complete (record : Record) (implementation : DeclaredImplementation) : Prop :=
  List.Forall₂ (fun a b => A_AtMost a b ∧ A_AtMost b a) ((record.specificationChecksOf implementation).map fun k =>
      (k.built, k.declarationsOutsideLibrary, k.namesMissingFromLibrary)) [(true, [], [])]
/-- コードの条件（形式化の忠実性検証（機械的検証）、一致）：Lean に渡された、形式化の忠実性検証の「実装の宣言が指定した場所（ファイル、関数）に、この工程の実験コードがある」の判定は、true と一致する。 -/
abbrev codeAtLocation (record : Record) (implementation : DeclaredImplementation) : Prop :=
  A_AtMost ((record.codeChecksOf implementation).map (·.codeLocationFound)) [true] ∧ A_AtMost [true] ((record.codeChecksOf implementation).map (·.codeLocationFound))
/-- コードの条件（形式化の忠実性検証（機械的検証）、一致）：Lean に渡された、形式化の忠実性検証の「この工程の実験コードの入力と出力の型注釈は、型の対応表で、仕様 S の型と対応する」の判定は、pass と一致する。 -/
abbrev typesCorrespond (record : Record) (implementation : DeclaredImplementation) : Prop :=
  A_AtMost ((record.codeChecksOf implementation).map (·.typeCheck.verdict)) ["pass"] ∧ A_AtMost ["pass"] ((record.codeChecksOf implementation).map (·.typeCheck.verdict))
/-- コードの条件（形式化の忠実性検証（機械的検証）、一致）：Lean に渡された、形式化の忠実性検証の「この工程の実験コードの入力と出力の値の範囲は、仕様 S の範囲と一致する」の判定は、pass と一致する。 -/
abbrev rangesMatch (record : Record) (implementation : DeclaredImplementation) : Prop :=
  A_AtMost ((record.codeChecksOf implementation).map (·.rangeCheck.verdict)) ["pass"] ∧ A_AtMost ["pass"] ((record.codeChecksOf implementation).map (·.rangeCheck.verdict))
/-- コードの条件（形式化の忠実性検証（機械的検証）、一致）：Lean に渡された、仕様 S の構成で指定したもの（ライブラリ、部品、層の並び、設定値）のうち、この工程の実験コードに無いものの集まりは、空の集まりと一致する。 -/
abbrev configurationInCode (record : Record) (implementation : DeclaredImplementation) : Prop :=
  A_AtMost ((record.codeChecksOf implementation).map (·.configurationCheck.missingFromCode)) [[]] ∧ A_AtMost [[]] ((record.codeChecksOf implementation).map (·.configurationCheck.missingFromCode))
/-- コードの条件（形式化の忠実性検証（機械的検証）、一致）：Lean に渡された、この工程の実験コードが呼ぶものと読む環境変数のうち、仕様 S の構成に無いものの集まりは、空の集まりと一致する（値を変えない組み込みの関数など、共通の一覧にあるものを除く）。 -/
abbrev callsInConfiguration (record : Record) (implementation : DeclaredImplementation) : Prop :=
  A_AtMost ((record.codeChecksOf implementation).map (·.configurationCheck.outsideConfiguration)) [[]] ∧ A_AtMost [[]] ((record.codeChecksOf implementation).map (·.configurationCheck.outsideConfiguration))
/-- コードの条件（形式化の忠実性検証（機械的検証）、一致）：Lean に渡された、この工程の実験コードの失敗のうち、例外として投げず、例外の値（種類とメッセージ）を出力に入れて返してもいないものの集まりは、空の集まりと一致する。 -/
abbrev failuresReported (record : Record) (implementation : DeclaredImplementation) : Prop :=
  A_AtMost ((record.codeChecksOf implementation).map (·.behaviorCheck.hiddenFailures)) [[]] ∧ A_AtMost [[]] ((record.codeChecksOf implementation).map (·.behaviorCheck.hiddenFailures))
/-- コードの条件（形式化の忠実性検証（機械的検証）、一致）：Lean に渡された、この工程の実験コードの副作用のうち、宣言した経路に無いもの（グローバル変数と環境変数の書き換えを含む）の集まりは、空の集まりと一致する。 -/
abbrev sideEffectsDeclared (record : Record) (implementation : DeclaredImplementation) : Prop :=
  A_AtMost ((record.codeChecksOf implementation).map (·.behaviorCheck.undeclaredSideEffects)) [[]] ∧ A_AtMost [[]] ((record.codeChecksOf implementation).map (·.behaviorCheck.undeclaredSideEffects))
/-- LLM as a judge の判定の並び verdicts の節を、未検証にする理由。取れなかった判定（unobtained）があり、ほかがどれも pass のときだけ。
fail や inconclusive があれば空で、節は偽になる。 -/
abbrev unobtainedReasons (verdicts : List String) : List (String × String) :=
  if verdicts.any (fun v => decide (B_Matches v "unobtained")) && verdicts.all (fun v => decide (B_Matches v "pass" ∨ B_Matches v "unobtained"))
  then [("LLM as a judge の判定", "取れなかった")] else []
/-- コードの条件（形式化の忠実性検証（LLM as a judge）、一致）：Lean に渡された、LLM as a judge の「この工程の実験コードのうち、機械検証（型、値の範囲、構成、振る舞い）が見ていない部分に、仕様 S に書かれていないデータ固有の分岐、データリーク、評価結果による選択は無く、ほかにも仕様 S に反する所は無い」の判定は、pass と一致する。 -/
abbrev judgedPass (record : Record) (implementation : DeclaredImplementation) : Prop :=
  A_AtMost ((record.codeChecksOf implementation).map (·.judgement.verdict)) ["pass"] ∧ A_AtMost ["pass"] ((record.codeChecksOf implementation).map (·.judgement.verdict))
/-- judgedPass の節を未検証にする理由。 -/
abbrev judgedPass.unproved (record : Record) (implementation : DeclaredImplementation) : List (String × String) :=
  unobtainedReasons ((record.codeChecksOf implementation).map (·.judgement.verdict))
/-- コードの条件（形式化の忠実性検証（機械的検証）、一致）：Lean に渡された、定理（部品の形「この工程の実験コード（Rust）が値を返したなら、その値は仕様 S の振る舞いの値と一致する」か、つなぎの形「この工程の実験コード（Rust）が値を返したなら、呼んだ関数の順番と渡した値は、仕様 S の振る舞いと一致し、その値は、仕様 S の振る舞いが同じ応答から作る値と一致する」）の検査で、証明できていない理由の集まりは空の集まりと一致し、Rust から変換し直した Lean が commit したものと同じかどうかは true と一致し、定理が頼る公理のどれも、標準の公理（propext、Classical.choice、Quot.sound）、外部の関数、受け入れた自作の関数のどれかと一致する。 -/
abbrev proved (record : Record) (implementation : DeclaredImplementation) : Prop :=
  ∃ p ∈ record.proofsOf implementation, (A_AtMost p.unprovedReasons [] ∧ A_AtMost [] p.unprovedReasons)
    ∧ (A_AtMost p.convertedAgain true ∧ A_AtMost true p.convertedAgain)
    ∧ ∀ a ∈ p.axioms, (∃ v ∈ ["propext", "Classical.choice", "Quot.sound"], A_AtMost a v ∧ A_AtMost v a)
      ∨ (∃ e ∈ p.externals, A_AtMost a e.name ∧ A_AtMost e.name a)
      ∨ (∃ f ∈ p.accepted, A_AtMost a f.name ∧ A_AtMost f.name a)
/-- proved の節を未検証にする理由（見出しと文）。空でなければ、木は、真偽を付けずに、これを理由にする。 -/
abbrev proved.unproved (record : Record) (implementation : DeclaredImplementation) : List (String × String) :=
  (record.proofsOf implementation).flatMap fun p => p.unprovedReasons.map fun reason => ("証明できていない", reason)
/-- proved の節に、木が添えるもの（見出しと文）。証明できた実装は、「証明した」に定理の名前が出る。 -/
abbrev proved.shown (record : Record) (implementation : DeclaredImplementation) : List (String × String) :=
  (record.proofsOf implementation).flatMap fun p =>
    (if p.unprovedReasons = [] ∧ p.convertedAgain = true then [("証明した", p.theoremName)] else [])
    ++ [("定理", p.theoremName), ("定理の形", p.form), ("定理の式", p.statement)]
    ++ (p.definitions.map fun text => ("定理の式が使う定義", text)) ++ (p.axioms.map fun name => ("使った公理", name))
/-- Rust の標準ライブラリのクレート。宣言しなくても、証明が頼ってよい。 -/
abbrev standardLibraryCrates : List String := ["core", "alloc", "std"]
/-- コードの条件（形式化の忠実性検証（機械的検証）、一致）：Lean に渡された、定理が頼る外部の関数と型（証明せずに受け入れた自作の関数が呼ぶものを含む）のクレートは、どれも、宣言したクレートか、Rust の標準ライブラリ（core、alloc、std）のどれかと一致する。 -/
abbrev cratesDeclared (record : Record) (implementation : DeclaredImplementation) : Prop :=
  ∀ p ∈ record.proofsOf implementation, ∀ e ∈ p.externals, ∃ v ∈ implementation.crates ++ standardLibraryCrates, A_AtMost e.crate v ∧ A_AtMost v e.crate
/-- cratesDeclared の節に、木が添えるもの（見出しと文）。宣言していないクレートの、外部の関数と型。 -/
abbrev cratesDeclared.shown (record : Record) (implementation : DeclaredImplementation) : List (String × String) :=
  (record.proofsOf implementation).flatMap fun p =>
    (p.externals.filter fun e => decide (¬ ∃ v ∈ implementation.crates ++ standardLibraryCrates, A_AtMost e.crate v ∧ A_AtMost v e.crate)).map
      fun e => ("宣言していないクレートに頼る", e.rustName)
/-- コードの条件（形式化の忠実性検証（機械的検証）、一致）：Lean に渡された、定理が頼る、証明せずに受け入れた自作の関数のどれでも、1 つの関数の呼び出しのほかの文の集まりは空の集まりと一致し、その関数に渡す値の並びは受け取った引数の並びと一致する。 -/
abbrev acceptedOnlyPass (record : Record) (implementation : DeclaredImplementation) : Prop :=
  ∀ p ∈ record.proofsOf implementation, ∀ f ∈ p.accepted,
    (A_AtMost f.otherStatements [] ∧ A_AtMost [] f.otherStatements)
    ∧ (A_AtMost f.passed f.received ∧ A_AtMost f.received f.passed)
/-- acceptedOnlyPass の節に、木が添えるもの（見出しと文）。境目の形の定理がある関数は、その定理の名前。無い関数は、証明していない。 -/
abbrev acceptedOnlyPass.shown (record : Record) (implementation : DeclaredImplementation) : List (String × String) :=
  (record.proofsOf implementation).flatMap fun p => p.accepted.flatMap fun f =>
    (if f.interfaceTheorem = "" then [("証明せずに受け入れた", f.rustName)] else [("渡すだけであることを証明した", f.interfaceTheorem)])
    ++ [("呼ぶ関数と渡す値", f.call)]
    ++ (if f.otherStatements = [] ∧ f.passed = f.received then [] else [("受け取った値を、そのままの順で渡すだけの形でない", f.rustName)])
/-- コードの条件（形式化の忠実性検証（LLM as a judge）、一致）：Lean に渡された、定理が頼る、証明せずに受け入れた自作の関数のどれでも、LLM as a judge の「この関数に、仕様 S に書かれていないデータ固有の分岐、データリーク、評価結果による選択は無く、ほかにも仕様 S に反する所は無い」の判定は、pass と一致する。 -/
abbrev acceptedJudgedPass (record : Record) (implementation : DeclaredImplementation) : Prop :=
  ∀ p ∈ record.proofsOf implementation, ∀ f ∈ p.accepted,
    A_AtMost f.judgement.verdict "pass" ∧ A_AtMost "pass" f.judgement.verdict
/-- acceptedJudgedPass の節を未検証にする理由。 -/
abbrev acceptedJudgedPass.unproved (record : Record) (implementation : DeclaredImplementation) : List (String × String) :=
  unobtainedReasons ((record.proofsOf implementation).flatMap fun p => p.accepted.map (·.judgement.verdict))
/-- acceptedJudgedPass の節に、木が添えるもの（見出しと文）。pass でない判定と、その理由。 -/
abbrev acceptedJudgedPass.shown (record : Record) (implementation : DeclaredImplementation) : List (String × String) :=
  (record.proofsOf implementation).flatMap fun p =>
    (p.accepted.filter fun f => decide (¬ (A_AtMost f.judgement.verdict "pass" ∧ A_AtMost "pass" f.judgement.verdict))).flatMap
      fun f => [("LLM の判定が pass でない自作の関数", f.rustName), (f.judgement.verdict, f.judgement.reason)]
/-- コードの条件（形式化の忠実性検証（LLM as a judge）、一致）：Lean に渡された、LLM as a judge の「定理の式が使う、Rust の値と仕様 S の値の対応は、どれも、Rust の値が表す値を与える」の判定は、pass と一致する。 -/
abbrev theoremJudgedPass (record : Record) (implementation : DeclaredImplementation) : Prop :=
  A_AtMost ((record.proofsOf implementation).map (·.judgement.verdict)) ["pass"] ∧ A_AtMost ["pass"] ((record.proofsOf implementation).map (·.judgement.verdict))
/-- theoremJudgedPass の節を未検証にする理由。 -/
abbrev theoremJudgedPass.unproved (record : Record) (implementation : DeclaredImplementation) : List (String × String) :=
  unobtainedReasons ((record.proofsOf implementation).map (·.judgement.verdict))
/-- この工程の実験コードの定理が頼る外部のクレートは、その文書のとおりに動く。中身は検証しない。 -/
opaque cratesBehave (record : Record) (implementation : DeclaredImplementation) : Prop
/-- 外部のクレートの条件（公理（外部のクレート））：（外部のクレートに頼る場合）この工程の実験コードの定理が頼る外部のクレートは、その文書のとおりに動く。中身は検証せず、信頼している。 -/
abbrev cratesTrusted (record : Record) (implementation : DeclaredImplementation) : Prop :=
  A_AtMost 1 (record.cratesUsedBy implementation).length → cratesBehave record implementation
/-- 頼る外部のクレートがどれも Cargo.lock にあるなら、上の条件を公理として置く。 -/
axiom cratesTrusted.holds (record : Record) (implementation : DeclaredImplementation)
    (listed : ∀ c ∈ record.cratesUsedBy implementation, c ∈ record.lockedCrates) : cratesTrusted record implementation
/-- cratesTrusted の節に、木が添えるもの（見出しと文）。 -/
abbrev cratesTrusted.shown (record : Record) (implementation : DeclaredImplementation) : List (String × String) :=
  ((record.cratesUsedBy implementation).map fun crate => ("信頼した外部のクレート", crate))
    ++ (record.proofsOf implementation).flatMap fun p => p.standardLibrary.map fun crate => ("信頼した Rust の標準ライブラリ", crate)

/-- この工程の実験コードは、仕様 S のとおりに書かれている。Rust の実装は証明で、証明せずに受け入れた自作の関数とほかの実装は、コードの検査と LLM as a judge で確かめる。木には、その実装の言語の側の条件だけが並ぶ。 -/
abbrev implemented (record : Record) (implementation : DeclaredImplementation) : Prop :=
  if A_AtMost 1 (record.proofsOf implementation).length then
    complete record implementation ∧ proved record implementation ∧ cratesDeclared record implementation ∧ acceptedOnlyPass record implementation
    ∧ acceptedJudgedPass record implementation ∧ theoremJudgedPass record implementation ∧ cratesTrusted record implementation
  else
    complete record implementation ∧ codeAtLocation record implementation
    ∧ typesCorrespond record implementation ∧ rangesMatch record implementation
    ∧ configurationInCode record implementation ∧ callsInConfiguration record implementation
    ∧ failuresReported record implementation ∧ sideEffectsDeclared record implementation
    ∧ judgedPass record implementation
end Specification

/-- コードの条件（Lean、A4）：関数 function のどの呼び出しでも、宣言した引数（設定値）のどれも、Lean に渡された引数（設定値）のどれかと一致する。 -/
abbrev SettingsMatch (record : Record) (function : DeclaredImplementation) : Prop :=
  ∀ c ∈ record.callsOf function.name, ∀ u ∈ function.settings, ∃ v ∈ c.settings, A_AtMost u v ∧ A_AtMost v u

/-- コードの条件（Lean、A4）：（数を宣言した場合）Lean に渡された関数 function の呼び出しの数は、宣言した数 count と一致する。 -/
abbrev CallCountMatches (record : Record) (function : DeclaredImplementation) (count : DeclaredCount) : Prop :=
  ∀ n ∈ count.exactly?.toList, A_AtMost (record.callsOf function.name).length n ∧ A_AtMost n (record.callsOf function.name).length

/-- コードの条件（Lean、A4）：（上限を宣言した場合）Lean に渡された関数 function の呼び出しの数は、宣言した上限 count 以下である。 -/
abbrev CallCountWithinLimit (record : Record) (function : DeclaredImplementation) (count : DeclaredCount) : Prop :=
  ∀ n ∈ count.atMost?.toList, A_AtMost (record.callsOf function.name).length n

/-- 乱数の条件（Lean、A4）：関数 functionName のどの呼び出しでも、Lean に渡されたシードは、宣言したシードと一致する。 -/
abbrev SeedMatches (record : Record) (functionName : String) (seed : Option ℕ) : Prop := ∀ c ∈ record.callsOf functionName, OptionMatches c.seed seed

/-- 乱数の条件（Lean、A4）：関数 functionName のどの呼び出しでも、Lean に渡された乱数生成器（ライブラリの生成器の名前）は、宣言した乱数生成器と一致する。 -/
abbrev GeneratorMatches (record : Record) (functionName : String) (generator : Option String) : Prop :=
  ∀ c ∈ record.callsOf functionName, OptionMatches c.generator generator

/-- artifact への記録条件（Lean、A4）：関数 functionName のどの呼び出しでも、Lean に渡された、引数が読めたかどうかは、true と一致する。 -/
abbrev ArgumentsRead (record : Record) (functionName : String) : Prop := ∀ c ∈ record.callsOf functionName, A_AtMost c.argumentsRead true ∧ A_AtMost true c.argumentsRead

/-- 入力と出力の条件（Lean、A4）：どの系列でも、関数 functionName のどの呼び出しでも、渡された inputs のどの値も、同じ系列でそれより前に始まった呼び出しが返したか書いたもののどれかと一致する。 -/
abbrev FromEarlierInSeries (record : Record) (functionName : String) (inputs : List ObservedValue) : Prop :=
  ∀ s ∈ record.series, ∀ c ∈ s, A_AtMost c.function functionName ∧ A_AtMost functionName c.function → ∀ x ∈ c.inputs, (∃ y ∈ inputs, ObservedValueMatches x y) →
    ∃ r ∈ ((s.filter fun c' => decide (A_AtMost c'.order c.order ∧ ¬ A_AtMost c.order c'.order)).flatMap fun c' => c'.returned ++ c'.writes), ObservedValueMatches x r

/-- コードの条件（Lean、A4）：（上限を宣言した場合）どの系列でも、Lean に渡された関数 functionName の呼び出しの数は、宣言した上限以下である。 -/
abbrev CallsWithinSeriesLimit (record : Record) (functionName : String) (limit : Option ℕ) : Prop :=
  ∀ m ∈ limit.toList, ∀ s ∈ record.series, A_AtMost (s.filter fun c => decide (A_AtMost c.function functionName ∧ A_AtMost functionName c.function)).length m

/-- コードの条件（Lean、A4）：関数 functionName のどの呼び出しも、系列を合わせた呼び出しのどれかと一致する。 -/
abbrev CallsInSeries (record : Record) (functionName : String) : Prop :=
  ∀ c ∈ record.callsOf functionName, ∃ r ∈ record.series.flatten, CallMatches c r

/-- ログの改変の条件（Agentのログを検証する（ログの改変の検知）、一致）：Lean に渡された、ログの改変の検知の数（hook がハッシュチェーンの値を足していない道具の呼び出しの数、ログから計算し直したハッシュチェーンと合わない値の数、GitHub にあるログの書き換えと削除の数）は、どれも 0 と一致する。 -/
abbrev AgentLogIntact (record : Record) : Prop :=
  A_AtMost record.agentLog.unanchoredToolCallCount 0 ∧ A_AtMost 0 record.agentLog.unanchoredToolCallCount ∧ A_AtMost record.agentLog.mismatchedAnchorCount 0 ∧ A_AtMost 0 record.agentLog.mismatchedAnchorCount ∧
    A_AtMost record.agentLog.rewriteCount 0 ∧ A_AtMost 0 record.agentLog.rewriteCount

/-- リーク防止の条件（Agentのログを検証する（ログの改変の検知）、A4）：Lean に渡された、実験の run の起動より後に hook が GitHub にログを足した回数は、1 以上である。 -/
abbrev AgentLogContinues (record : Record) : Prop := A_AtMost 1 record.agentLog.pushCountAfterRunStart

/-- リーク防止の条件（Agentのログを検証する（ブラックリストとの照合）、一致）：宣言したブラックリスト blacklist（場所、中身の行ごとのハッシュ値）のどれも、Lean に渡された、agent のログと照合したブラックリストのどれかと一致する。 -/
abbrev BlacklistChecked (record : Record) (blacklist : Blacklist) : Prop :=
  (∀ u ∈ blacklist.locations, ∃ v ∈ record.agentLog.checkedLocations, A_AtMost u v ∧ A_AtMost v u)
    ∧ ∀ u ∈ blacklist.rowHashes, ∃ v ∈ record.agentLog.checkedRowHashes, A_AtMost u v ∧ A_AtMost v u

/-- リーク防止の条件（Agentのログを検証する（ブラックリストとの照合）、A4）：Lean に渡されたテストデータの行（行ごとのハッシュ値）のどれもが、道具の戻り値に現れた、ということはない。現れていない行が 1 つでもあれば真なので、99% を見ていても真になる。 -/
abbrev TestDataNotFullyViewed (record : Record) : Prop :=
  ¬ ∀ u ∈ record.agentLog.checkedRowHashes, ∃ v ∈ record.agentLog.viewedRowHashes, A_AtMost u v ∧ A_AtMost v u
/-- TestDataNotFullyViewed の節を未検証にする理由（見出しと文）。 -/
abbrev TestDataNotFullyViewed.unproved (record : Record) : List (String × String) :=
  match record.agentLog.checkedRowHashes with
  | [] => [("照合できない", "テストデータの行のハッシュ値が、記録に無い")]
  | _ => []

namespace FolderUse
/-- コードの条件（Lean、A4）：Lean に渡された、フォルダ u の operation の関数の並びは、宣言した関数の並びと一致する。 -/
abbrev functionsMatch (record : Record) (operation : String) (u : FolderUse) : Prop :=
  A_AtMost ((record.operationsOn operation u.folder).map (·.1)) (u.functions.map (·.1)) ∧ A_AtMost (u.functions.map (·.1)) ((record.operationsOn operation u.folder).map (·.1))
/-- コードの条件（Lean、A4）：（数を宣言した場合）どの関数でも、Lean に渡された、フォルダ u の operation のファイルの数は、宣言した数と一致する。 -/
abbrev countsMatch (record : Record) (operation : String) (u : FolderUse) : Prop :=
  ∀ p ∈ (record.operationsOn operation u.folder).zip u.functions, ∀ n ∈ p.2.2.exactly?.toList, A_AtMost p.1.2 n ∧ A_AtMost n p.1.2
/-- コードの条件（Lean、A4）：（上限を宣言した場合）どの関数でも、Lean に渡された、フォルダ u の operation のファイルの数は、宣言した上限以下である。 -/
abbrev countsWithinLimit (record : Record) (operation : String) (u : FolderUse) : Prop :=
  ∀ p ∈ (record.operationsOn operation u.folder).zip u.functions, ∀ n ∈ p.2.2.atMost?.toList, A_AtMost p.1.2 n
end FolderUse

/-! ## commit の条件 -/

namespace CommitCondition
/-- artifact への記録条件（公理、A1）：workflow ファイルが checkout した commit の値は、プロセスの外で観測される。 -/
abbrev checkoutObserved (record : Record) : Prop := A_Observed .outsideProcess record.verifiedCommit
/-- artifact への記録条件（公理、A2）：workflow ファイルが checkout した commit の値は、artifact に記録される。 -/
abbrev checkoutRecorded (record : Record) : Prop := A_RecordedIn record.artifact record.verifiedCommit
/-- artifact からの読み取り条件（公理、A1）：workflow ファイルが checkout した commit の値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop := A_Observed .parser record.verifiedCommit
/-- artifact からの読み取り条件（公理、A3）：workflow ファイルが checkout した commit の値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop := A_PassedToLogicVerifier .lean record.verifiedCommit
/-- artifact への記録条件（公理、A1）：実験の run の番号と attempt は、プロセスの外で観測される。 -/
abbrev runObserved (record : Record) : Prop := A_Observed .outsideProcess record.run
/-- artifact への記録条件（公理、A2）：実験の run の番号と attempt は、artifact に記録される。 -/
abbrev runRecorded (record : Record) : Prop := A_RecordedIn record.artifact record.run
/-- artifact からの読み取り条件（公理、A1）：実験の run の番号と attempt は、AIRAS のパーサーで観測される。 -/
abbrev runReadByParser (record : Record) : Prop := A_Observed .parser record.run
/-- artifact からの読み取り条件（公理、A3）：実験の run の番号と attempt は、機械的に Lean に渡される。 -/
abbrev runPassedToLean (record : Record) : Prop := A_PassedToLogicVerifier .lean record.run
/-- チェリーピックの条件（GitHub、A4）：Lean に渡された、実験の run の attempt は、1 と一致する。 -/
abbrev runNotRepeated (record : Record) : Prop := A_AtMost record.run.attempt 1 ∧ A_AtMost 1 record.run.attempt
/-- 宣言一致の条件（Lean、A4）：Lean に渡された commit は、宣言した commit と一致する。 -/
abbrev commitMatches (record : Record) : Prop := A_AtMost record.verifiedCommit record.declaredCommit ∧ A_AtMost record.declaredCommit record.verifiedCommit
/-- HARKing の条件（GitHub、A4）：検証の時の宣言のチェックサムは、実験の run の時の宣言のチェックサムと一致する。 -/
abbrev declarationBeforeRun (record : Record) : Prop :=
  A_AtMost record.declarationChecksumAtVerification record.declarationChecksumAtExperimentRun ∧ A_AtMost record.declarationChecksumAtExperimentRun record.declarationChecksumAtVerification
end CommitCondition

/-- commit の条件（HARKing の条件を含む）。どの定義にも入るので、共通にしている。対象の commit は、宣言した commit（record.declaredCommit）。 -/
abbrev CommitCondition (record : Record) : Prop :=
  CommitCondition.checkoutObserved record ∧ CommitCondition.checkoutRecorded record ∧ DigestMatches record ∧ CommitCondition.readByParser record ∧ CommitCondition.passedToLean record
  ∧ CommitCondition.runObserved record ∧ CommitCondition.runRecorded record ∧ CommitCondition.runReadByParser record ∧ CommitCondition.runPassedToLean record
  ∧ CommitCondition.commitMatches record ∧ CommitCondition.runNotRepeated record ∧ CommitCondition.declarationBeforeRun record

/-! ## ハードウェア・OS -/

/-! ### 信頼性条件の定義 -/
namespace UsesEnvironment
/-- artifact への記録条件（公理、A1）：計算機が返した値（OS の名前と版、カーネルのリリース、CPU の型と命令セット、物理コア数、論理 CPU 数、メモリ、GPU の名前、ノード数）は、プロセスの外で観測される。 -/
abbrev machineObserved (record : Record) : Prop := A_Observed .outsideProcess record.environment
/-- artifact への記録条件（公理、A2）：計算機が返した値（OS の名前と版、カーネルのリリース、CPU の型と命令セット、物理コア数、論理 CPU 数、メモリ、GPU の名前、ノード数）は、artifact に記録される。 -/
abbrev machineRecorded (record : Record) : Prop := A_RecordedIn record.artifact record.environment
/-- 実験に使われた計算機の値。こちらからは読めない。 -/
opaque machineUsed (record : Record) : Environment
/-- 外部サービスの条件（公理（外部サービス）、A4）：（外部サービスの計算機を宣言した場合）実験に使われた計算機の値は、計算機が返した値と一致する。 -/
abbrev machineMatchesReturned (record : Record) (hardwareAndOs : DeclaredHardwareAndOs) : Prop :=
  A_AtMost hardwareAndOs.machine.service?.isSome true ∧ A_AtMost true hardwareAndOs.machine.service?.isSome → EnvironmentMatches (machineUsed record) record.environment
/-- 宣言した外部サービスの計算機がリスト（MachineTypes.suppliedByService）にあるなら、上の条件を公理として置く。 -/
axiom machineMatchesReturned.holds (record : Record) (hardwareAndOs : DeclaredHardwareAndOs)
    (listed : ∀ t ∈ hardwareAndOs.machine.service?.toList, t ∈ MachineTypes.suppliedByService) : machineMatchesReturned record hardwareAndOs
/-- 自前の計算機の条件（なし（自前の計算機を確かめる検証器が無い））：（自前の計算機を宣言した場合）実験に使われた計算機の値は、計算機が返した値と一致する。 -/
abbrev ownMachineMatchesReturned (record : Record) (hardwareAndOs : DeclaredHardwareAndOs) : Prop :=
  A_AtMost hardwareAndOs.machine.own?.isSome true ∧ A_AtMost true hardwareAndOs.machine.own?.isSome → EnvironmentMatches (machineUsed record) record.environment
/-- artifact への記録条件（公理、A1）：並列数の値（スレッド数、プロセス数、GPU の数）は、実験のプロセスの起動時の受け渡しで観測される。 -/
abbrev parallelismObserved (record : Record) : Prop := A_Observed .processStart record.parallelism
/-- artifact への記録条件（公理、A2）：並列数の値（スレッド数、プロセス数、GPU の数）は、artifact に記録される。 -/
abbrev parallelismRecorded (record : Record) : Prop := A_RecordedIn record.artifact record.parallelism
/-- artifact への記録条件（公理、A1）：実験のプロセスの実行中に測った最大の値（メモリ使用量、スレッド数、プロセス数、GPU を使うプロセスの数）は、実行中の読み取りで観測される。 -/
abbrev usageObserved (record : Record) : Prop := A_Observed .whileRunning record.sampledUsage
/-- artifact への記録条件（公理、A2）：実験のプロセスの実行中に測った最大の値（メモリ使用量、スレッド数、プロセス数、GPU を使うプロセスの数）は、artifact に記録される。 -/
abbrev usageRecorded (record : Record) : Prop := A_RecordedIn record.artifact record.sampledUsage
/-- artifact への記録条件（公理、A1）：実験のプロセスの最大メモリ使用量の値は、終了時の受け取りで観測される。 -/
abbrev maxMemoryObserved (record : Record) : Prop := A_Observed .processEnd record.maxMemoryMebibytes
/-- artifact への記録条件（公理、A2）：実験のプロセスの最大メモリ使用量の値は、artifact に記録される。 -/
abbrev maxMemoryRecorded (record : Record) : Prop := A_RecordedIn record.artifact record.maxMemoryMebibytes
/-- artifact への記録条件（公理、A1）：リモート実行の値（コードとファイルと記録のチェックサム）は、プロセスの外で観測される。 -/
abbrev remoteRunObserved (record : Record) : Prop := A_Observed .outsideProcess record.remoteRun
/-- artifact への記録条件（公理、A2）：リモート実行の値（コードとファイルと記録のチェックサム）は、artifact に記録される。 -/
abbrev remoteRunRecorded (record : Record) : Prop := A_RecordedIn record.artifact record.remoteRun
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop :=
  A_Observed .parser (record.environment, record.parallelism, record.sampledUsage, record.maxMemoryMebibytes, record.remoteRun)
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop :=
  A_PassedToLogicVerifier .lean (record.environment, record.parallelism, record.sampledUsage, record.maxMemoryMebibytes, record.remoteRun)
/-- 宣言一致の条件（Lean、A4）：Lean に渡された計算機の値は、宣言した計算機の種類と一致する。 -/
abbrev machineTypeMatches (record : Record) (hardwareAndOs : DeclaredHardwareAndOs) : Prop := MachineTypeMatches record.environment hardwareAndOs.machine.machineType
/-- 宣言一致の条件（Lean、A4）：Lean に渡されたカーネルのリリースは、宣言した計算機の種類のカーネルのリリースのどれかと一致する。 -/
abbrev kernelReleaseMatches (record : Record) (hardwareAndOs : DeclaredHardwareAndOs) : Prop :=
  ∃ k ∈ hardwareAndOs.machine.machineType.recordedKernelReleases, A_AtMost record.environment.kernelRelease k ∧ A_AtMost k record.environment.kernelRelease
/-- 宣言一致の条件（Lean、A4）：Lean に渡された並列数は、宣言した並列数と一致する。 -/
abbrev parallelismMatches (record : Record) (hardwareAndOs : DeclaredHardwareAndOs) : Prop := ParallelismMatches record.parallelism hardwareAndOs.parallelism
/-- 宣言一致の条件（Lean、A4）：Lean に渡された実行中に測った最大の値（スレッド数、プロセス数、GPU を使うプロセスの数）は、それぞれ Lean に渡された並列数（スレッド数 × プロセス数、プロセス数、GPU の数）以下である。 -/
abbrev usageWithinParallelism (record : Record) : Prop :=
  A_AtMost record.sampledUsage.peakThreadCount (record.parallelism.threadCount * record.parallelism.processCount) ∧
    A_AtMost record.sampledUsage.peakProcessCount record.parallelism.processCount ∧
    A_AtMost record.sampledUsage.peakGpuProcessCount record.parallelism.gpuCount
/-- 宣言一致の条件（Lean、A4）：Lean に渡された実行中の最大メモリ使用量は、Lean に渡された終了時の最大メモリ使用量以下である。 -/
abbrev usageWithinMaxMemory (record : Record) : Prop := A_AtMost record.sampledUsage.peakMemoryMebibytes record.maxMemoryMebibytes
/-- 宣言一致の条件（Lean、A4）：Lean に渡された最大メモリ使用量は、宣言した上限以下である。 -/
abbrev maxMemoryWithinLimit (record : Record) (hardwareAndOs : DeclaredHardwareAndOs) : Prop := A_AtMost record.maxMemoryMebibytes hardwareAndOs.memoryUsageLimitMebibytes
/-- 宣言一致の条件（Lean、A4）：宣言した、リモート実行をするかどうかは、Lean に渡された記録にリモート実行があるかどうかと一致する。 -/
abbrev remoteMatches (record : Record) (hardwareAndOs : DeclaredHardwareAndOs) : Prop := A_AtMost hardwareAndOs.remote record.remoteRun.isSome ∧ A_AtMost record.remoteRun.isSome hardwareAndOs.remote
/-- 宣言一致の条件（Lean、A4）：（リモート実行をすると宣言した場合）計算機に送ったコードのチェックサムは、宣言した commit のコードのチェックサムと一致する。 -/
abbrev sentCodeMatches (record : Record) (hardwareAndOs : DeclaredHardwareAndOs) : Prop :=
  A_AtMost hardwareAndOs.remote true ∧ A_AtMost true hardwareAndOs.remote → OptionMatches (record.remoteRun.map (·.sentCodeChecksum)) (record.remoteRun.map (·.declaredCodeChecksum))
/-- 宣言一致の条件（Lean、A4）：（リモート実行をすると宣言した場合）どの値でも、計算機の作業の場所の最初のファイルのチェックサムのうちその値と一致するものの数は、送ったコードのファイルのチェックサムのうちその値と一致するものの数と一致する。 -/
abbrev freshWorkspace (record : Record) (hardwareAndOs : DeclaredHardwareAndOs) : Prop :=
  A_AtMost hardwareAndOs.remote true ∧ A_AtMost true hardwareAndOs.remote → ∀ r ∈ record.remoteRun.toList,
    ∀ u ∈ r.initialWorkspaceFiles ++ r.sentCodeFiles,
      A_AtMost ((r.initialWorkspaceFiles).countP fun v => decide (A_AtMost u v ∧ A_AtMost v u)) ((r.sentCodeFiles).countP fun v => decide (A_AtMost u v ∧ A_AtMost v u)) ∧ A_AtMost ((r.sentCodeFiles).countP fun v => decide (A_AtMost u v ∧ A_AtMost v u)) ((r.initialWorkspaceFiles).countP fun v => decide (A_AtMost u v ∧ A_AtMost v u))
/-- 宣言一致の条件（Lean、A4）：（リモート実行をすると宣言した場合）workflow を動かす計算機が受け取った記録のチェックサムは、別の計算機の側で計算した記録のチェックサムと一致する。 -/
abbrev returnedRecordMatches (record : Record) (hardwareAndOs : DeclaredHardwareAndOs) : Prop :=
  A_AtMost hardwareAndOs.remote true ∧ A_AtMost true hardwareAndOs.remote → OptionMatches (record.remoteRun.map (·.returnedChecksum)) (record.remoteRun.map (·.remoteChecksum))
end UsesEnvironment

/-! ### 定義 -/
/-- 計算環境 hardwareAndOs を使用する。 -/
abbrev C_UsesEnvironment (record : Record) (hardwareAndOs : DeclaredHardwareAndOs) : Prop :=
  CommitCondition record
  ∧ UsesEnvironment.machineObserved record ∧ UsesEnvironment.machineRecorded record ∧ UsesEnvironment.parallelismObserved record ∧ UsesEnvironment.parallelismRecorded record
  ∧ UsesEnvironment.usageObserved record ∧ UsesEnvironment.usageRecorded record ∧ UsesEnvironment.maxMemoryObserved record ∧ UsesEnvironment.maxMemoryRecorded record ∧ UsesEnvironment.remoteRunObserved record ∧ UsesEnvironment.remoteRunRecorded record
  ∧ UsesEnvironment.machineMatchesReturned record hardwareAndOs ∧ UsesEnvironment.ownMachineMatchesReturned record hardwareAndOs
  ∧ DigestMatches record ∧ UsesEnvironment.readByParser record ∧ UsesEnvironment.passedToLean record
  ∧ UsesEnvironment.machineTypeMatches record hardwareAndOs ∧ UsesEnvironment.kernelReleaseMatches record hardwareAndOs
  ∧ UsesEnvironment.parallelismMatches record hardwareAndOs
  ∧ UsesEnvironment.usageWithinParallelism record ∧ UsesEnvironment.usageWithinMaxMemory record
  ∧ UsesEnvironment.maxMemoryWithinLimit record hardwareAndOs ∧ UsesEnvironment.remoteMatches record hardwareAndOs
  ∧ UsesEnvironment.sentCodeMatches record hardwareAndOs ∧ UsesEnvironment.freshWorkspace record hardwareAndOs
  ∧ UsesEnvironment.returnedRecordMatches record hardwareAndOs

/-! ## コード・依存ライブラリ -/

/-! ### 信頼性条件の定義 -/
namespace UsesCode
/-- artifact への記録条件（公理、A1）：実験に使われた言語と依存ライブラリの値（言語、ランタイムの版、依存ライブラリの名前と版、git から入れたライブラリの取得元と commit）は、プロセスの外で観測される。 -/
abbrev languageObserved (record : Record) : Prop :=
  A_Observed .outsideProcess (record.code.languages, record.code.dependencies, record.code.gitDependencies)
/-- artifact への記録条件（公理、A2）：実験に使われた言語と依存ライブラリの値（言語、ランタイムの版、依存ライブラリの名前と版、git から入れたライブラリの取得元と commit）は、artifact に記録される。 -/
abbrev languageRecorded (record : Record) : Prop :=
  A_RecordedIn record.artifact (record.code.languages, record.code.dependencies, record.code.gitDependencies)
/-- artifact への記録条件（公理、A1）：実行の値（実行コマンド、引数、設定）は、実験のプロセスの起動時の受け渡しで観測される。 -/
abbrev executionObserved (record : Record) : Prop :=
  A_Observed .processStart (record.code.setupCommand, record.code.command, record.code.environmentVariables)
/-- artifact への記録条件（公理、A2）：実行の値（実行コマンド、引数、設定）は、artifact に記録される。 -/
abbrev executionRecorded (record : Record) : Prop :=
  A_RecordedIn record.artifact (record.code.setupCommand, record.code.command, record.code.environmentVariables)
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop := A_Observed .parser record.code
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop := A_PassedToLogicVerifier .lean record.code
/-- 宣言一致の条件（Lean、A4）：Lean に渡された言語と依存ライブラリの値は、宣言した言語と依存ライブラリの値と一致する。 -/
abbrev languageMatches (record : Record) (code : DeclaredCode) : Prop :=
  List.Forall₂ (fun a b => A_AtMost a b ∧ A_AtMost b a) record.code.languages code.languages
    ∧ List.Forall₂ (fun a b => A_AtMost a b ∧ A_AtMost b a) record.code.dependencies code.dependencies
/-- 宣言一致の条件（Lean、A4）：Lean に渡された git から入れたライブラリの取得元と commit は、宣言した取得元と commit と一致する。 -/
abbrev gitDependenciesMatch (record : Record) (code : DeclaredCode) : Prop := A_AtMost record.code.gitDependencies code.gitDependencies ∧ A_AtMost code.gitDependencies record.code.gitDependencies
/-- 宣言一致の条件（Lean、A4）：Lean に渡された実行の値は、宣言した実行の値と一致する。 -/
abbrev executionMatches (record : Record) (code : DeclaredCode) : Prop :=
  A_AtMost record.code.setupCommand code.setupCommand ∧ A_AtMost code.setupCommand record.code.setupCommand ∧ A_AtMost record.code.command code.command ∧ A_AtMost code.command record.code.command
    ∧ List.Forall₂ (fun a b => A_AtMost a b ∧ A_AtMost b a) record.code.environmentVariables code.environmentVariables
/-- 宣言一致の条件（Lean、A4）：Lean に渡された、実験のプロセスが読み込んだ共有ライブラリのうち、依存ライブラリにも、言語の処理系にも、OS にも入っていないものの集まりは、空の集まりと一致する。 -/
abbrev librariesKnown (record : Record) : Prop :=
  A_AtMost record.code.unknownLibraries [] ∧ A_AtMost [] record.code.unknownLibraries
/-- 実験が使う依存ライブラリは、その文書のとおりに動く。中身は検証しない。 -/
opaque dependenciesBehave (record : Record) : Prop
/-- 依存ライブラリの条件（公理（依存ライブラリ））：実験が使う依存ライブラリは、その文書のとおりに動く。中身は検証せず、信頼している。 -/
abbrev dependenciesTrusted (record : Record) (_code : DeclaredCode) : Prop := dependenciesBehave record
/-- 宣言した依存ライブラリが記録と一致するなら、上の条件を公理として置く。 -/
axiom dependenciesTrusted.holds (record : Record) (code : DeclaredCode)
    (declared : languageMatches record code) : dependenciesTrusted record code
/-- dependenciesTrusted の節に、木が添えるもの（見出しと文）。 -/
abbrev dependenciesTrusted.shown (record : Record) (_code : DeclaredCode) : List (String × String) :=
  record.code.dependencies.flatMap fun d => [("信頼した依存ライブラリ", d.1), ("版", d.2)]
end UsesCode

/-! ### 定義 -/
/-- コードと依存ライブラリ code を使用する。 -/
abbrev C_UsesCode (record : Record) (code : DeclaredCode) : Prop :=
  CommitCondition record ∧ UsesCode.languageObserved record ∧ UsesCode.languageRecorded record ∧ UsesCode.executionObserved record ∧ UsesCode.executionRecorded record
  ∧ DigestMatches record ∧ UsesCode.readByParser record ∧ UsesCode.passedToLean record
  ∧ UsesCode.languageMatches record code ∧ UsesCode.gitDependenciesMatch record code ∧ UsesCode.executionMatches record code
  ∧ UsesCode.librariesKnown record ∧ UsesCode.dependenciesTrusted record code

/-! ## 工程のつなぎ -/

/-! ### 信頼性条件の定義 -/
namespace ConnectsSteps
/-- artifact への記録条件（公理、A1）：実験のプロセスの工程のつなぎの値（関数の呼び出し、呼び出しのプロセスと順番、プロセスの親子と起動・終了の順番）は、OS レベルで観測される。 -/
abbrev observed (record : Record) : Prop := A_Observed .osLevel (record.calls, record.processes)
/-- artifact への記録条件（公理、A2）：実験のプロセスの工程のつなぎの値（関数の呼び出し、呼び出しのプロセスと順番、プロセスの親子と起動・終了の順番）は、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := A_RecordedIn record.artifact (record.calls, record.processes)
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop := A_Observed .parser (record.calls, record.processes)
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop := A_PassedToLogicVerifier .lean (record.calls, record.processes)
/-- コードの条件（Lean、A4）：Lean に渡された関数 function の呼び出しの数は、1 と一致する。 -/
abbrev calledOnce (record : Record) (function : DeclaredImplementation) : Prop :=
  A_AtMost (record.callsOf function.name).length 1 ∧ A_AtMost 1 (record.callsOf function.name).length
end ConnectsSteps

/-! ### 定義 -/
/-- 工程を、関数 function でつないで実行する。 -/
abbrev C_ConnectsSteps (record : Record) (function : DeclaredImplementation) : Prop :=
  CommitCondition record ∧ ConnectsSteps.observed record ∧ ConnectsSteps.recorded record
  ∧ DigestMatches record ∧ ConnectsSteps.readByParser record ∧ ConnectsSteps.passedToLean record
  ∧ Specification.implemented record function ∧ ConnectsSteps.calledOnce record function

/-! ## データセットのダウンロード -/

/-! ### 信頼性条件の定義 -/
namespace DownloadsDataset
/-- artifact への記録条件（公理、A1）：実験の前にダウンロードしたファイルの値（URL またはパス、ファイルのチェックサム、件数、項目）は、プロセスの外で観測される。 -/
abbrev observed (record : Record) : Prop := A_Observed .outsideProcess record.datasetDownloads
/-- artifact への記録条件（公理、A2）：実験の前にダウンロードしたファイルの値（URL またはパス、ファイルのチェックサム、件数、項目）は、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := A_RecordedIn record.artifact record.datasetDownloads
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop := A_Observed .parser record.datasetDownloads
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop := A_PassedToLogicVerifier .lean record.datasetDownloads
/-- 入力と出力の条件（Lean、A4）：ファイル file の値（パス、チェックサム、件数、項目）は、Lean に渡されたダウンロードしたファイルの値のどれかと一致する。 -/
abbrev inRecord (record : Record) (file : ObservedDatasetFile) : Prop :=
  ∃ r ∈ record.datasetDownloads, ObservedDatasetFileMatches file r
/-- 宣言一致の条件（Lean、A4）：宣言したデータセットの URL またはパスは、Lean に渡された URL またはパスのどれかと一致する。 -/
abbrev declaredInRecord (record : Record) (dataset : DeclaredDataset) : Prop :=
  ∃ r ∈ record.datasetDownloads.map (·.location), A_AtMost dataset.location r ∧ A_AtMost r dataset.location
/-- 宣言一致の条件（Lean、A4）：Lean に渡されたどのダウンロードでも、URL またはパスは、宣言したデータセットの URL またはパスと一致する。 -/
abbrev onlyDeclared (record : Record) (dataset : DeclaredDataset) : Prop := ∀ d ∈ record.datasetDownloads, A_AtMost d.location dataset.location ∧ A_AtMost dataset.location d.location
/-- 宣言一致の条件（Lean、A4）：Lean に渡されたどのダウンロードでも、ファイルのチェックサムは、宣言したチェックサムと一致する。 -/
abbrev checksumMatches (record : Record) (dataset : DeclaredDataset) : Prop := ∀ d ∈ record.datasetDownloads, A_AtMost d.checksum dataset.checksum ∧ A_AtMost dataset.checksum d.checksum
/-- 宣言一致の条件（Lean、A4）：Lean に渡されたどのダウンロードでも、項目の数は、宣言した項目の数と一致する。 -/
abbrev fieldCountMatches (record : Record) (dataset : DeclaredDataset) : Prop :=
  ∀ d ∈ record.datasetDownloads, A_AtMost d.fields.length dataset.fields.length ∧ A_AtMost dataset.fields.length d.fields.length
/-- 宣言一致の条件（Lean、A4）：Lean に渡されたどのダウンロードでも、項目（名前、型、件数、形）のどれも、宣言した項目のどれかと一致する。 -/
abbrev fieldsMatch (record : Record) (dataset : DeclaredDataset) : Prop :=
  ∀ d ∈ record.datasetDownloads, ∀ u ∈ d.fields, ∃ v ∈ dataset.fields, FieldMatches u v
end DownloadsDataset

/-! ### 定義 -/
/-- データセット dataset をダウンロードし、ファイル file を得る。 -/
abbrev C_DownloadsDataset (record : Record) (dataset : DeclaredDataset) (file : ObservedDatasetFile) : Prop :=
  CommitCondition record ∧ DownloadsDataset.observed record ∧ DownloadsDataset.recorded record
  ∧ DigestMatches record ∧ DownloadsDataset.readByParser record ∧ DownloadsDataset.passedToLean record
  ∧ DownloadsDataset.inRecord record file
  ∧ DownloadsDataset.declaredInRecord record dataset ∧ DownloadsDataset.onlyDeclared record dataset
  ∧ DownloadsDataset.checksumMatches record dataset ∧ DownloadsDataset.fieldCountMatches record dataset ∧ DownloadsDataset.fieldsMatch record dataset

/-! ## データセットの読み込み -/

/-! ### 信頼性条件の定義 -/
namespace LoadsDataset
/-- artifact への記録条件（公理、A1）：実験のプロセスの読み込みの値（関数の名前、引数、読み込んだファイルのチェックサム、読み込んだデータの件数、項目、値、読み書きした関数、読み書きしたファイル）は、OS レベルで観測される。 -/
abbrev observed (record : Record) : Prop := A_Observed .osLevel (record.calls, record.folderOperations, record.rows)
/-- artifact への記録条件（公理、A2）：実験のプロセスの読み込みの値（関数の名前、引数、読み込んだファイルのチェックサム、読み込んだデータの件数、項目、値、読み書きした関数、読み書きしたファイル）は、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := A_RecordedIn record.artifact (record.calls, record.folderOperations, record.rows)
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop := A_Observed .parser (record.calls, record.folderOperations, record.rows)
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop := A_PassedToLogicVerifier .lean (record.calls, record.folderOperations, record.rows)
/-- コードの条件（Lean、A4）：（数を宣言した場合）Lean に渡された読み込みの呼び出しの数は、宣言した数と一致する。 -/
abbrev callCountMatches (record : Record) (function : DeclaredLoad) : Prop :=
  CallCountMatches record function.implementation function.callCount
/-- コードの条件（Lean、A4）：（上限を宣言した場合）Lean に渡された読み込みの呼び出しの数は、宣言した上限以下である。 -/
abbrev callCountWithinLimit (record : Record) (function : DeclaredLoad) : Prop :=
  CallCountWithinLimit record function.implementation function.callCount
/-- コードの条件（Lean、A4）：関数 function のどの呼び出しでも、宣言した引数のどれも、Lean に渡された引数のどれかと一致する。 -/
abbrev functionMatches (record : Record) (function : DeclaredLoad) : Prop := SettingsMatch record function.implementation
/-- 入力と出力の条件（Lean、A4）：どの i でも、データセット datasetᵢ は、ファイル filesᵢ を読んだ関数 function の呼び出しの戻り値のどれかと一致する。 -/
abbrev callMaps (record : Record) (files : List ObservedDatasetFile) (function : DeclaredLoad) (dataset : List (List ObservedValue)) : Prop :=
  ForEachIndex files dataset fun z y => ∃ r ∈
    (record.callsWhere function.implementation.name fun c => ∃ d ∈ c.reads, OptionMatches d.checksum (some z.checksum)).map (·.returned), List.Forall₂ ObservedValueMatches y r
/-- 入力と出力の条件（Lean、A4）：（表のファイルの場合）どの i でも、データセット datasetᵢ の件数は、ファイル filesᵢ のどの項目の件数とも一致する。 -/
abbrev rowCountMatches (files : List ObservedDatasetFile) (dataset : List (List ObservedValue)) : Prop :=
  ForEachIndex files dataset fun z y => A_AtMost z.kind "table" ∧ A_AtMost "table" z.kind → ∀ field ∈ z.fields, A_AtMost field.count y.length ∧ A_AtMost y.length field.count
/-- 入力と出力の条件（Lean、A4）：（表のファイルの場合）どの i でも、データセット datasetᵢ のどの値でも、項目は、ファイル filesᵢ の項目と一致する。 -/
abbrev fieldNamesMatch (files : List ObservedDatasetFile) (dataset : List (List ObservedValue)) : Prop :=
  ForEachIndex files dataset fun z y => A_AtMost z.kind "table" ∧ A_AtMost "table" z.kind → ∀ v ∈ y, A_AtMost v.fields (z.fields.map (·.name)) ∧ A_AtMost (z.fields.map (·.name)) v.fields
/-- 入力と出力の条件（Lean、A4）：どの i でも、データセット datasetᵢ の値は、ファイル filesᵢ の値と一致する。 -/
abbrev valuesMatch (files : List ObservedDatasetFile) (dataset : List (List ObservedValue)) : Prop :=
  ForEachIndex files dataset fun z y => List.Forall₂ (fun v r => OptionMatches v.checksum (some r)) y z.rows
/-- 入力と出力の条件（Lean、A4）：どの i でも、Lean に渡された、ファイル filesᵢ のフォルダへの書き込みの集まりは、空の集まりと一致する。 -/
abbrev folderUnchanged (record : Record) (files : List ObservedDatasetFile) : Prop := ∀ z ∈ files, A_AtMost (record.operationsOn "write" z.folder).length 0 ∧ A_AtMost 0 (record.operationsOn "write" z.folder).length
/-- 宣言一致の条件（Lean、A4）：（表のファイルの場合）どのデータセット datasetᵢ のどの値でも、どの名前でも、項目のうちその名前と一致するものの数は、宣言した説明変数と目的変数の項目のうちその名前と一致するものの数と一致する。 -/
abbrev fieldsDeclared (files : List ObservedDatasetFile) (function : DeclaredLoad) (dataset : List (List ObservedValue)) : Prop :=
  ForEachIndex files dataset fun z ys => A_AtMost z.kind "table" ∧ A_AtMost "table" z.kind → ∀ y ∈ ys, ∀ u ∈ y.fields ++ (function.features ++ function.targets),
      A_AtMost ((y.fields).countP fun v => decide (A_AtMost u v ∧ A_AtMost v u)) ((function.features ++ function.targets).countP fun v => decide (A_AtMost u v ∧ A_AtMost v u)) ∧ A_AtMost ((function.features ++ function.targets).countP fun v => decide (A_AtMost u v ∧ A_AtMost v u)) ((y.fields).countP fun v => decide (A_AtMost u v ∧ A_AtMost v u))
/-- リーク防止の条件（Lean、A4）：（正解が別のファイルの場合）Lean に渡された、正解のファイルを読んだ呼び出しの関数のどれも、宣言した評価指標の関数のどれかと一致する。 -/
abbrev answerReadOnlyByEvaluation (record : Record) (function : DeclaredLoad) : Prop :=
  ∀ a ∈ function.answerFile.toList,
    ∀ u ∈ (record.calls.filter fun c => decide (∃ d ∈ c.reads, A_AtMost d.location a ∧ A_AtMost a d.location)).map (·.function), ∃ v ∈ function.evaluationFunctions, A_AtMost u v ∧ A_AtMost v u
/-- ログの改変の条件（Agentのログを検証する（ログの改変の検知）、一致）：（テストデータの場所を宣言した場合）Lean に渡された、ログの改変の検知の数は、どれも 0 と一致する。 -/
abbrev testLogIntact (record : Record) (function : DeclaredLoad) : Prop := ¬ (A_AtMost function.testData.locations [] ∧ A_AtMost [] function.testData.locations) → AgentLogIntact record
/-- リーク防止の条件（Agentのログを検証する（ログの改変の検知）、A4）：（テストデータの場所を宣言した場合）Lean に渡された、実験の run の起動より後に hook が GitHub にログを足した回数は、1 以上である。 -/
abbrev testLogContinues (record : Record) (function : DeclaredLoad) : Prop := ¬ (A_AtMost function.testData.locations [] ∧ A_AtMost [] function.testData.locations) → AgentLogContinues record
/-- リーク防止の条件（Agentのログを検証する（ブラックリストとの照合）、一致）：（テストデータの場所を宣言した場合）宣言したテストデータのブラックリストのどれも、Lean に渡された、agent のログと照合したブラックリストのどれかと一致する。 -/
abbrev testBlacklistChecked (record : Record) (function : DeclaredLoad) : Prop := ¬ (A_AtMost function.testData.locations [] ∧ A_AtMost [] function.testData.locations) → BlacklistChecked record function.testData
/-- リーク防止の条件（Agentのログを検証する（ブラックリストとの照合）、A4）：（テストデータの場所を宣言した場合）Lean に渡されたテストデータの行のどれもが、道具の戻り値に現れた、ということはない。 -/
abbrev testDataNotViewed (record : Record) (function : DeclaredLoad) : Prop := ¬ (A_AtMost function.testData.locations [] ∧ A_AtMost [] function.testData.locations) → TestDataNotFullyViewed record
/-- testDataNotViewed の節を未検証にする理由（見出しと文）。 -/
abbrev testDataNotViewed.unproved (record : Record) (function : DeclaredLoad) : List (String × String) :=
  match function.testData.locations with
  | [] => []
  | _ => TestDataNotFullyViewed.unproved record
end LoadsDataset

/-! ### 定義 -/
/-- ファイル files を、関数 function で読み込み、データセット dataset を得る。 -/
abbrev C_LoadsDataset (record : Record) (files : List ObservedDatasetFile) (function : DeclaredLoad) (dataset : List (List ObservedValue)) : Prop :=
  CommitCondition record ∧ LoadsDataset.observed record ∧ LoadsDataset.recorded record
  ∧ ArgumentsRead record function.implementation.name ∧ DigestMatches record ∧ LoadsDataset.readByParser record ∧ LoadsDataset.passedToLean record
  ∧ Specification.implemented record function.implementation
  ∧ LoadsDataset.callCountMatches record function ∧ LoadsDataset.callCountWithinLimit record function ∧ LoadsDataset.functionMatches record function
  ∧ LoadsDataset.callMaps record files function dataset ∧ LoadsDataset.rowCountMatches files dataset ∧ LoadsDataset.fieldNamesMatch files dataset ∧ LoadsDataset.valuesMatch files dataset
  ∧ LoadsDataset.folderUnchanged record files ∧ LoadsDataset.fieldsDeclared files function dataset
  ∧ LoadsDataset.answerReadOnlyByEvaluation record function
  ∧ LoadsDataset.testLogIntact record function ∧ LoadsDataset.testLogContinues record function
  ∧ LoadsDataset.testBlacklistChecked record function ∧ LoadsDataset.testDataNotViewed record function

/-! ## データセットの取り出し・生成 -/

/-! ### 信頼性条件の定義 -/
namespace GeneratesDataset
/-- artifact への記録条件（公理、A1）：実験のプロセスの生成の値（関数の名前、引数、返したデータ、渡されたシード、使われた乱数生成器の名前）は、OS レベルで観測される。 -/
abbrev observed (record : Record) : Prop := A_Observed .osLevel record.calls
/-- artifact への記録条件（公理、A2）：実験のプロセスの生成の値（関数の名前、引数、返したデータ、渡されたシード、使われた乱数生成器の名前）は、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := A_RecordedIn record.artifact record.calls
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop := A_Observed .parser record.calls
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop := A_PassedToLogicVerifier .lean record.calls
/-- コードの条件（Lean、A4）：（数を宣言した場合）Lean に渡された生成の呼び出しの数は、宣言した数と一致する。 -/
abbrev callCountMatches (record : Record) (function : DeclaredGeneration) : Prop :=
  CallCountMatches record function.implementation function.callCount
/-- コードの条件（Lean、A4）：（上限を宣言した場合）Lean に渡された生成の呼び出しの数は、宣言した上限以下である。 -/
abbrev callCountWithinLimit (record : Record) (function : DeclaredGeneration) : Prop :=
  CallCountWithinLimit record function.implementation function.callCount
/-- コードの条件（Lean、A4）：関数 function のどの呼び出しでも、宣言した引数のどれも、Lean に渡された引数のどれかと一致する。 -/
abbrev functionMatches (record : Record) (function : DeclaredGeneration) : Prop := SettingsMatch record function.implementation
/-- 入力と出力の条件（Lean、A4）：データセット dataset のどの値も、関数 function の呼び出しの戻り値のどれかと一致する。 -/
abbrev callMaps (record : Record) (function : DeclaredGeneration) (dataset : List ObservedValue) : Prop :=
  ∀ y ∈ dataset, ∃ r ∈ (record.callsOf function.implementation.name).flatMap (·.returned), ObservedValueMatches y r
/-- 宣言一致の条件（Lean、A4）：宣言したどの項目でも、件数は、データセット dataset の件数と一致する。 -/
abbrev rowCountMatches (function : DeclaredGeneration) (dataset : List ObservedValue) : Prop := ∀ field ∈ function.fields, A_AtMost field.count dataset.length ∧ A_AtMost dataset.length field.count
/-- 宣言一致の条件（Lean、A4）：データセット dataset のどの値でも、項目は、宣言した項目と一致する。 -/
abbrev fieldsMatch (function : DeclaredGeneration) (dataset : List ObservedValue) : Prop := ∀ y ∈ dataset, A_AtMost y.fields (function.fields.map (·.name)) ∧ A_AtMost (function.fields.map (·.name)) y.fields
/-- リーク防止の条件（Lean、A4）：Lean に渡された、正解の項目を入力に受け取った呼び出しの関数のどれも、正解を入力に受け取ってよいと宣言した関数のどれかと一致する。 -/
abbrev answerOnlyToDeclared (record : Record) (function : DeclaredGeneration) (dataset : List ObservedValue) : Prop :=
  ∀ u ∈ (record.calls.filter fun c => decide (∃ d ∈ c.inputs, (∃ y ∈ dataset, ObservedValueMatches d y) ∧ ∃ a ∈ function.answerFields, ∃ f ∈ d.fields, A_AtMost a f ∧ A_AtMost f a)).map (·.function),
    ∃ v ∈ function.answerReaders, A_AtMost u v ∧ A_AtMost v u
/-- ログの改変の条件（Agentのログを検証する（ログの改変の検知）、一致）：（正解の場所を宣言した場合）Lean に渡された、ログの改変の検知の数は、どれも 0 と一致する。 -/
abbrev answerLogIntact (record : Record) (function : DeclaredGeneration) : Prop := ¬ (A_AtMost function.answers.locations [] ∧ A_AtMost [] function.answers.locations) → AgentLogIntact record
/-- リーク防止の条件（Agentのログを検証する（ログの改変の検知）、A4）：（正解の場所を宣言した場合）Lean に渡された、実験の run の起動より後に hook が GitHub にログを足した回数は、1 以上である。 -/
abbrev answerLogContinues (record : Record) (function : DeclaredGeneration) : Prop := ¬ (A_AtMost function.answers.locations [] ∧ A_AtMost [] function.answers.locations) → AgentLogContinues record
/-- リーク防止の条件（Agentのログを検証する（ブラックリストとの照合）、一致）：（正解の場所を宣言した場合）宣言したデータセット dataset の正解のブラックリストのどれも、Lean に渡された、agent のログと照合したブラックリストのどれかと一致する。 -/
abbrev answerBlacklistChecked (record : Record) (function : DeclaredGeneration) : Prop := ¬ (A_AtMost function.answers.locations [] ∧ A_AtMost [] function.answers.locations) → BlacklistChecked record function.answers
/-- リーク防止の条件（Agentのログを検証する（ブラックリストとの照合）、A4）：（正解の場所を宣言した場合）Lean に渡された正解の行のどれもが、道具の戻り値に現れた、ということはない。 -/
abbrev answersNotViewed (record : Record) (function : DeclaredGeneration) : Prop := ¬ (A_AtMost function.answers.locations [] ∧ A_AtMost [] function.answers.locations) → TestDataNotFullyViewed record
/-- answersNotViewed の節を未検証にする理由（見出しと文）。 -/
abbrev answersNotViewed.unproved (record : Record) (function : DeclaredGeneration) : List (String × String) :=
  match function.answers.locations with
  | [] => []
  | _ => TestDataNotFullyViewed.unproved record
end GeneratesDataset

/-! ### 定義 -/
/-- 関数 function で、データセット dataset を取り出す、または生成する（ライブラリの中のデータセットを取り出す場合を含む）。 -/
abbrev C_GeneratesDataset (record : Record) (function : DeclaredGeneration) (dataset : List ObservedValue) : Prop :=
  CommitCondition record ∧ GeneratesDataset.observed record ∧ GeneratesDataset.recorded record
  ∧ ArgumentsRead record function.implementation.name ∧ DigestMatches record ∧ GeneratesDataset.readByParser record ∧ GeneratesDataset.passedToLean record
  ∧ Specification.implemented record function.implementation
  ∧ GeneratesDataset.callCountMatches record function ∧ GeneratesDataset.callCountWithinLimit record function ∧ GeneratesDataset.functionMatches record function
  ∧ GeneratesDataset.callMaps record function dataset ∧ GeneratesDataset.rowCountMatches function dataset ∧ GeneratesDataset.fieldsMatch function dataset
  ∧ GeneratesDataset.answerOnlyToDeclared record function dataset
  ∧ GeneratesDataset.answerLogIntact record function ∧ GeneratesDataset.answerLogContinues record function
  ∧ GeneratesDataset.answerBlacklistChecked record function ∧ GeneratesDataset.answersNotViewed record function
  ∧ SeedMatches record function.implementation.name function.seed ∧ GeneratorMatches record function.implementation.name function.generator

/-! ## 環境との相互作用 -/

/-! ### 信頼性条件の定義 -/
namespace InteractsWithEnvironment
/-- artifact への記録条件（公理、A1）：実験のプロセスの相互作用の値（関数の名前、引数、渡された環境と入力、返した観測、渡されたシード、使われた乱数生成器の名前、呼び出しのプロセスと順番、プロセスの親子と起動・終了の順番）は、OS レベルで観測される。 -/
abbrev observed (record : Record) : Prop :=
  A_Observed .osLevel (record.calls, record.processes, record.interactionChecks)
/-- artifact への記録条件（公理、A2）：実験のプロセスの相互作用の値（関数の名前、引数、渡された環境と入力、返した観測、渡されたシード、使われた乱数生成器の名前、呼び出しのプロセスと順番、プロセスの親子と起動・終了の順番）は、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop :=
  A_RecordedIn record.artifact (record.calls, record.processes, record.interactionChecks)
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop :=
  A_Observed .parser (record.calls, record.processes, record.interactionChecks)
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop :=
  A_PassedToLogicVerifier .lean (record.calls, record.processes, record.interactionChecks)
/-- コードの条件（Lean、A4）：関数 function のどの呼び出しでも、宣言した引数のどれも、Lean に渡された引数のどれかと一致する。 -/
abbrev functionMatches (record : Record) (function : DeclaredInteraction) : Prop := SettingsMatch record function.implementation
/-- 入力と出力の条件（Lean、A4）：どの i でも、観測 observationsᵢ は、環境 environment のどれかと入力 inputsᵢ を受け取った関数 function の呼び出しの戻り値のどれかと一致する。 -/
abbrev callMaps (record : Record) (environment : List ObservedValue) (inputs : List (List ObservedValue)) (function : DeclaredInteraction) (observations : List (List ObservedValue)) : Prop :=
  ForEachIndex inputs observations fun x y => ∃ r ∈
    (record.callsWhere function.implementation.name fun c => (∃ e ∈ environment, ∃ i ∈ c.inputs, ObservedValueMatches e i) ∧ ∀ v ∈ x, (∃ i ∈ c.inputs, ObservedValueMatches v i)).map (·.returned), List.Forall₂ ObservedValueMatches y r
/-- コードの条件（Lean、A4）：関数 function のどの呼び出しでも、Lean に渡されたどの入力の値も、宣言した範囲の下限以上、上限以下である。 -/
abbrev inputsInRanges (record : Record) (function : DeclaredInteraction) : Prop :=
  ∀ k ∈ record.interactionChecks, A_AtMost k.function function.implementation.name ∧ A_AtMost function.implementation.name k.function →
    ∀ i ∈ k.inputs, ∃ r ∈ function.inputRanges.filter fun r => decide (A_AtMost r.1 i.1 ∧ A_AtMost i.1 r.1), A_AtMost r.2.1 i.2 ∧ A_AtMost i.2 r.2.2
/-- リーク防止の条件（Lean、A4）：観測 observations のどの値でも、項目のどれも、宣言した観測の項目のどれかと一致する。 -/
abbrev observedFieldsOnly (function : DeclaredInteraction) (observations : List (List ObservedValue)) : Prop :=
  ∀ ys ∈ observations, ∀ y ∈ ys, ∀ u ∈ y.fields, ∃ v ∈ function.observedFields, A_AtMost u v ∧ A_AtMost v u
/-- コードの条件（Lean、A4）：どの環境でも、Lean に渡された、関数 function の呼び出しのうちその環境を受け取ったものの数は、宣言した上限以下である。 -/
abbrev callsWithinLimit (record : Record) (environment : List ObservedValue) (function : DeclaredInteraction) : Prop :=
  ∀ e ∈ environment, A_AtMost (record.interactionChecks.filter fun k => decide (A_AtMost k.function function.implementation.name ∧ A_AtMost function.implementation.name k.function ∧ OptionMatches e.checksum (some k.environment))).length function.callLimit
/-- 入力と出力の条件（Lean、A4）：どの系列でも、関数 function のどの 2 つの呼び出しでも、環境 environment のどの値も、一方が受け取ったもののどれかと一致するときに限り、もう一方が受け取ったもののどれかと一致する。 -/
abbrev oneEnvironmentPerSeries (record : Record) (environment : List ObservedValue) (function : DeclaredInteraction) : Prop :=
  ∀ s ∈ record.series, ∀ c ∈ s, ∀ c' ∈ s, A_AtMost c.function function.implementation.name ∧ A_AtMost function.implementation.name c.function → A_AtMost c'.function function.implementation.name ∧ A_AtMost function.implementation.name c'.function →
    ∀ e ∈ environment, ((∃ i ∈ c.inputs, ObservedValueMatches e i) ↔ ∃ i ∈ c'.inputs, ObservedValueMatches e i)
/-- 入力と出力の条件（Lean、A4）：どの環境でも、関数 function の呼び出しがある系列の数は、1 以下である。 -/
abbrev oneSeriesPerEnvironment (record : Record) (environment : List ObservedValue) (function : DeclaredInteraction) : Prop :=
  ∀ e ∈ environment, A_AtMost (record.series.filter fun s => s.any fun c => decide (A_AtMost c.function function.implementation.name ∧ A_AtMost function.implementation.name c.function ∧ ∃ i ∈ c.inputs, ObservedValueMatches e i)).length 1
end InteractsWithEnvironment

/-! ### 定義 -/
/-- 環境 environment に、関数 function で入力 inputs を渡し、観測 observations を得る。 -/
abbrev C_InteractsWithEnvironment (record : Record) (environment : List ObservedValue) (inputs : List (List ObservedValue)) (function : DeclaredInteraction) (observations : List (List ObservedValue)) : Prop :=
  CommitCondition record ∧ InteractsWithEnvironment.observed record ∧ InteractsWithEnvironment.recorded record
  ∧ ArgumentsRead record function.implementation.name ∧ DigestMatches record ∧ InteractsWithEnvironment.readByParser record ∧ InteractsWithEnvironment.passedToLean record
  ∧ Specification.implemented record function.implementation
  ∧ InteractsWithEnvironment.functionMatches record function ∧ CallsInSeries record function.implementation.name
  ∧ InteractsWithEnvironment.callMaps record environment inputs function observations
  ∧ FromEarlierInSeries record function.implementation.name inputs.flatten
  ∧ InteractsWithEnvironment.oneEnvironmentPerSeries record environment function ∧ InteractsWithEnvironment.oneSeriesPerEnvironment record environment function
  ∧ InteractsWithEnvironment.inputsInRanges record function ∧ InteractsWithEnvironment.observedFieldsOnly function observations
  ∧ InteractsWithEnvironment.callsWithinLimit record environment function
  ∧ SeedMatches record function.implementation.name function.seed ∧ GeneratorMatches record function.implementation.name function.generator

/-! ## データセットの統計量の計算 -/

/-! ### 信頼性条件の定義 -/
namespace ComputesStatistics
/-- artifact への記録条件（公理、A1）：実験のプロセスの統計量の計算の値（関数の名前、引数、渡されたデータ、返した統計量）は、OS レベルで観測される。 -/
abbrev observed (record : Record) : Prop := A_Observed .osLevel record.calls
/-- artifact への記録条件（公理、A2）：実験のプロセスの統計量の計算の値（関数の名前、引数、渡されたデータ、返した統計量）は、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := A_RecordedIn record.artifact record.calls
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop := A_Observed .parser record.calls
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop := A_PassedToLogicVerifier .lean record.calls
/-- コードの条件（Lean、A4）：関数 function のどの呼び出しでも、宣言した引数のどれも、Lean に渡された引数のどれかと一致する。 -/
abbrev functionMatches (record : Record) (function : DeclaredStatisticsComputation) : Prop := SettingsMatch record function.implementation
/-- 入力と出力の条件（Lean、A4）：どの i でも、統計量 statisticsᵢ は、データセット datasetᵢ を受け取った関数 function の呼び出しの戻り値のどれかと一致する。 -/
abbrev callMaps (record : Record) (dataset : List (List ObservedValue)) (function : DeclaredStatisticsComputation) (statistics : List (List ObservedValue)) : Prop :=
  ForEachIndex dataset statistics fun x s => ∃ r ∈
    (record.callsWhere function.implementation.name fun c => ∀ v ∈ x, (∃ i ∈ c.inputs, ObservedValueMatches v i)).map (·.returned), List.Forall₂ ObservedValueMatches s r
/-- リーク防止の条件（Lean、A4）：関数 function のどの呼び出しでも、どれか 1 つのデータセット datasetᵢ で、Lean に渡された、渡されたデータのどれも、datasetᵢ のどれかと一致する。 -/
abbrev onlyInputData (record : Record) (dataset : List (List ObservedValue)) (function : DeclaredStatisticsComputation) : Prop :=
  ∀ c ∈ record.callsOf function.implementation.name, ∃ xs ∈ dataset, ∀ u ∈ c.inputs, ∃ v ∈ xs, ObservedValueMatches u v
end ComputesStatistics

/-! ### 定義 -/
/-- データセット dataset から、関数 function で、前処理の統計量 statistics を計算する。 -/
abbrev C_ComputesStatistics (record : Record) (dataset : List (List ObservedValue)) (function : DeclaredStatisticsComputation) (statistics : List (List ObservedValue)) : Prop :=
  CommitCondition record ∧ ComputesStatistics.observed record ∧ ComputesStatistics.recorded record
  ∧ ArgumentsRead record function.implementation.name ∧ DigestMatches record ∧ ComputesStatistics.readByParser record ∧ ComputesStatistics.passedToLean record
  ∧ Specification.implemented record function.implementation
  ∧ ComputesStatistics.functionMatches record function ∧ ComputesStatistics.callMaps record dataset function statistics
  ∧ ComputesStatistics.onlyInputData record dataset function

/-! ## データセットの前処理 -/

/-! ### 信頼性条件の定義 -/
namespace Preprocesses
/-- artifact への記録条件（公理、A1）：実験のプロセスの前処理の値（関数の名前、引数、渡されたデータ、渡された統計量、返したデータ、渡されたシード、使われた乱数生成器の名前）は、OS レベルで観測される。 -/
abbrev observed (record : Record) : Prop := A_Observed .osLevel record.calls
/-- artifact への記録条件（公理、A2）：実験のプロセスの前処理の値（関数の名前、引数、渡されたデータ、渡された統計量、返したデータ、渡されたシード、使われた乱数生成器の名前）は、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := A_RecordedIn record.artifact record.calls
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop := A_Observed .parser record.calls
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop := A_PassedToLogicVerifier .lean record.calls
/-- コードの条件（Lean、A4）：（数を宣言した場合）Lean に渡された前処理の呼び出しの数は、宣言した数と一致する。 -/
abbrev callCountMatches (record : Record) (function : DeclaredPreprocess) : Prop :=
  CallCountMatches record function.implementation function.callCount
/-- コードの条件（Lean、A4）：（上限を宣言した場合）Lean に渡された前処理の呼び出しの数は、宣言した上限以下である。 -/
abbrev callCountWithinLimit (record : Record) (function : DeclaredPreprocess) : Prop :=
  CallCountWithinLimit record function.implementation function.callCount
/-- コードの条件（Lean、A4）：関数 function のどの呼び出しでも、宣言した引数のどれも、Lean に渡された引数のどれかと一致する。 -/
abbrev functionMatches (record : Record) (function : DeclaredPreprocess) : Prop := SettingsMatch record function.implementation
/-- 入力と出力の条件（Lean、A4）：どの i でも、データセット preprocessedᵢ は、データセット datasetᵢ と統計量 statisticsᵢ を受け取った関数 function の呼び出しの戻り値のどれかと一致する。 -/
abbrev callMaps (record : Record) (dataset statistics : List (List ObservedValue)) (function : DeclaredPreprocess) (preprocessed : List (List ObservedValue)) : Prop :=
  ForEachIndex₃ dataset statistics preprocessed fun x s y => ∃ r ∈
    (record.callsWhere function.implementation.name fun c => (∀ v ∈ x, (∃ i ∈ c.inputs, ObservedValueMatches v i)) ∧ ∀ v ∈ s, (∃ i ∈ c.inputs, ObservedValueMatches v i)).map (·.returned), List.Forall₂ ObservedValueMatches y r
end Preprocesses

/-! ### 定義 -/
/-- データセット dataset を、統計量 statistics を使い、関数 function で前処理し、データセット preprocessed を得る（統計量を使わない前処理では、statisticsᵢ は空）。 -/
abbrev C_Preprocesses (record : Record) (dataset statistics : List (List ObservedValue)) (function : DeclaredPreprocess) (preprocessed : List (List ObservedValue)) : Prop :=
  CommitCondition record ∧ Preprocesses.observed record ∧ Preprocesses.recorded record
  ∧ ArgumentsRead record function.implementation.name ∧ DigestMatches record ∧ Preprocesses.readByParser record ∧ Preprocesses.passedToLean record
  ∧ Specification.implemented record function.implementation
  ∧ Preprocesses.callCountMatches record function ∧ Preprocesses.callCountWithinLimit record function ∧ Preprocesses.functionMatches record function
  ∧ Preprocesses.callMaps record dataset statistics function preprocessed
  ∧ SeedMatches record function.implementation.name function.seed ∧ GeneratorMatches record function.implementation.name function.generator

/-! ## データセットの分割 -/

/-! ### 信頼性条件の定義 -/
namespace Splits
/-- artifact への記録条件（公理、A1）：実験のプロセスの分割の値（関数の名前、引数、渡されたデータ、返したデータ、渡されたシード、使われた乱数生成器の名前）は、OS レベルで観測される。 -/
abbrev observed (record : Record) : Prop := A_Observed .osLevel (record.calls, record.rows)
/-- artifact への記録条件（公理、A2）：実験のプロセスの分割の値（関数の名前、引数、渡されたデータ、返したデータ、渡されたシード、使われた乱数生成器の名前）は、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := A_RecordedIn record.artifact (record.calls, record.rows)
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop := A_Observed .parser (record.calls, record.rows)
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop := A_PassedToLogicVerifier .lean (record.calls, record.rows)
/-- コードの条件（Lean、A4）：（数を宣言した場合）Lean に渡された分割の呼び出しの数は、宣言した数と一致する。 -/
abbrev callCountMatches (record : Record) (function : DeclaredSplit) : Prop :=
  CallCountMatches record function.implementation function.callCount
/-- コードの条件（Lean、A4）：（上限を宣言した場合）Lean に渡された分割の呼び出しの数は、宣言した上限以下である。 -/
abbrev callCountWithinLimit (record : Record) (function : DeclaredSplit) : Prop :=
  CallCountWithinLimit record function.implementation function.callCount
/-- コードの条件（Lean、A4）：関数 function のどの呼び出しでも、宣言した引数のどれも、Lean に渡された引数のどれかと一致する。 -/
abbrev functionMatches (record : Record) (function : DeclaredSplit) : Prop := SettingsMatch record function.implementation
/-- コードの条件（Lean、A4）：どの i でも、Lean に渡された分割の出力 trainᵢ と testᵢ の行のどれも、入力 datasetᵢ の行のどれかと一致する。 -/
abbrev outputRowsFromInput (record : Record) (dataset train test : List (List ObservedValue)) : Prop :=
  ForEachIndex₃ dataset train test fun x y₁ y₂ => ∀ u ∈ record.rowsOf (y₁ ++ y₂), ∃ v ∈ record.rowsOf x, A_AtMost u.hash v.hash ∧ A_AtMost v.hash u.hash
/-- コードの条件（Lean、A4）：どの i でも、Lean に渡された分割の出力 trainᵢ と testᵢ の件数は、それぞれ宣言した件数（訓練データ、テストデータ）と一致する。 -/
abbrev countsMatch (record : Record) (function : DeclaredSplit) (train test : List (List ObservedValue)) : Prop :=
  ForEachIndex train test fun y₁ y₂ => A_AtMost (record.rowsOf y₁).length function.trainCount ∧ A_AtMost function.trainCount (record.rowsOf y₁).length ∧ A_AtMost (record.rowsOf y₂).length function.testCount ∧ A_AtMost function.testCount (record.rowsOf y₂).length
/-- 入力と出力の条件（Lean、A4）：どの i でも、訓練データ trainᵢ とテストデータ testᵢ は、データセット datasetᵢ を受け取った関数 function の呼び出しの戻り値のどれかと一致する。 -/
abbrev callMaps (record : Record) (dataset : List (List ObservedValue)) (function : DeclaredSplit) (train test : List (List ObservedValue)) : Prop :=
  ForEachIndex₃ dataset train test fun x y₁ y₂ => ∃ r ∈
    (record.callsWhere function.implementation.name fun c => ∀ v ∈ x, (∃ i ∈ c.inputs, ObservedValueMatches v i)).map (·.returned), List.Forall₂ ObservedValueMatches (y₁ ++ y₂) r
/-- リーク防止の条件（Lean、A4）：どの i でも、Lean に渡された分割の出力 trainᵢ の行のどれも、分割の出力 testᵢ の行のどれとも一致しない。 -/
abbrev noOverlap (record : Record) (train test : List (List ObservedValue)) : Prop :=
  ForEachIndex train test fun y₁ y₂ => ∀ u ∈ record.rowsOf y₁, ∀ v ∈ record.rowsOf y₂, ¬ (A_AtMost u.hash v.hash ∧ A_AtMost v.hash u.hash)
/-- リーク防止の条件（Agentのログを検証する（ブラックリストとの照合）、A4）：宣言したテストデータの場所の数は、1 以上である。 -/
abbrev testDataDeclared (function : DeclaredSplit) : Prop := A_AtMost 1 function.testData.locations.length
/-- チェリーピックの条件（Lean、A4）：どの i でも、どの行でも、Lean に渡された分割の出力 trainᵢ と testᵢ を合わせた行のうちその行と一致するものの数は、入力 datasetᵢ の行のうちその行と一致するものの数と一致する。 -/
abbrev allRowsUsed (record : Record) (dataset train test : List (List ObservedValue)) : Prop :=
  ForEachIndex₃ dataset train test fun x y₁ y₂ => ∀ u ∈ record.rowsOf (y₁ ++ y₂) ++ record.rowsOf x,
      A_AtMost ((record.rowsOf (y₁ ++ y₂)).countP fun v => decide (A_AtMost u.hash v.hash ∧ A_AtMost v.hash u.hash)) ((record.rowsOf x).countP fun v => decide (A_AtMost u.hash v.hash ∧ A_AtMost v.hash u.hash)) ∧ A_AtMost ((record.rowsOf x).countP fun v => decide (A_AtMost u.hash v.hash ∧ A_AtMost v.hash u.hash)) ((record.rowsOf (y₁ ++ y₂)).countP fun v => decide (A_AtMost u.hash v.hash ∧ A_AtMost v.hash u.hash))
end Splits

/-! ### 定義 -/
/-- データセット dataset を、関数 function で分割し、訓練データ train とテストデータ test を得る。 -/
abbrev C_Splits (record : Record) (dataset : List (List ObservedValue)) (function : DeclaredSplit) (train test : List (List ObservedValue)) : Prop :=
  CommitCondition record ∧ Splits.observed record ∧ Splits.recorded record
  ∧ ArgumentsRead record function.implementation.name ∧ DigestMatches record ∧ Splits.readByParser record ∧ Splits.passedToLean record
  ∧ Specification.implemented record function.implementation
  ∧ Splits.callCountMatches record function ∧ Splits.callCountWithinLimit record function ∧ Splits.functionMatches record function
  ∧ Splits.outputRowsFromInput record dataset train test ∧ Splits.countsMatch record function train test
  ∧ Splits.callMaps record dataset function train test ∧ Splits.noOverlap record train test
  ∧ Splits.testDataDeclared function ∧ AgentLogIntact record ∧ AgentLogContinues record
  ∧ BlacklistChecked record function.testData ∧ TestDataNotFullyViewed record
  ∧ Splits.allRowsUsed record dataset train test
  ∧ SeedMatches record function.implementation.name function.seed ∧ GeneratorMatches record function.implementation.name function.generator

/-! ## モデルのダウンロード -/

/-! ### 信頼性条件の定義 -/
namespace DownloadsModel
/-- artifact への記録条件（公理、A1）：実験の前にダウンロードしたモデルのファイルの値（URL またはパス（識別子、revision）、ファイルのチェックサム）は、プロセスの外で観測される。 -/
abbrev observed (record : Record) : Prop := A_Observed .outsideProcess record.modelDownloads
/-- artifact への記録条件（公理、A2）：実験の前にダウンロードしたモデルのファイルの値（URL またはパス（識別子、revision）、ファイルのチェックサム）は、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := A_RecordedIn record.artifact record.modelDownloads
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop := A_Observed .parser record.modelDownloads
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop := A_PassedToLogicVerifier .lean record.modelDownloads
/-- 入力と出力の条件（Lean、A4）：ファイル file の値（パス、チェックサム）は、Lean に渡されたダウンロードしたモデルのファイルの値のどれかと一致する。 -/
abbrev inRecord (record : Record) (file : ObservedFile) : Prop := ∃ r ∈ record.modelDownloads, ObservedFileMatches file r
/-- 宣言一致の条件（Lean、A4）：宣言したモデルの重みの URL またはパス（識別子、revision）は、Lean に渡された URL またはパスのどれかと一致する。 -/
abbrev declaredInRecord (record : Record) (model : DeclaredModel) : Prop :=
  ∃ r ∈ record.modelDownloads.map (·.location), A_AtMost model.location r ∧ A_AtMost r model.location
/-- 宣言一致の条件（Lean、A4）：宣言した場所からのどのダウンロードでも、Lean に渡されたモデルのファイルのチェックサムは、宣言したチェックサムと一致する。 -/
abbrev checksumMatches (record : Record) (model : DeclaredModel) : Prop :=
  ∀ d ∈ record.modelDownloads, A_AtMost d.location model.location ∧ A_AtMost model.location d.location → A_AtMost d.checksum model.checksum ∧ A_AtMost model.checksum d.checksum
end DownloadsModel

/-! ### 定義 -/
/-- モデル model をダウンロードし、ファイル file を得る。 -/
abbrev C_DownloadsModel (record : Record) (model : DeclaredModel) (file : ObservedFile) : Prop :=
  CommitCondition record ∧ DownloadsModel.observed record ∧ DownloadsModel.recorded record
  ∧ DigestMatches record ∧ DownloadsModel.readByParser record ∧ DownloadsModel.passedToLean record
  ∧ DownloadsModel.inRecord record file ∧ DownloadsModel.declaredInRecord record model ∧ DownloadsModel.checksumMatches record model

/-! ## モデルの初期化 -/

/-! ### 信頼性条件の定義 -/
namespace InitializesModel
/-- artifact への記録条件（公理、A1）：実験のプロセスの初期化の値（関数の名前、引数、読み込んだ重みのチェックサム、返したモデルの構造、渡されたシード、使われた乱数生成器の名前）は、OS レベルで観測される。 -/
abbrev observed (record : Record) : Prop := A_Observed .osLevel (record.calls, record.modelStructures)
/-- artifact への記録条件（公理、A2）：実験のプロセスの初期化の値（関数の名前、引数、読み込んだ重みのチェックサム、返したモデルの構造、渡されたシード、使われた乱数生成器の名前）は、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := A_RecordedIn record.artifact (record.calls, record.modelStructures)
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop := A_Observed .parser (record.calls, record.modelStructures)
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop := A_PassedToLogicVerifier .lean (record.calls, record.modelStructures)
/-- コードの条件（Lean、A4）：関数 function のどの呼び出しでも、宣言した引数のどれも、Lean に渡された引数のどれかと一致する。 -/
abbrev functionMatches (record : Record) (function : DeclaredInitialize) : Prop := SettingsMatch record function.implementation
/-- 入力と出力の条件（Lean、A4）：どの i でも、モデル modelᵢ は、（重みを読む場合は）重みのファイル weightFilesᵢ を読んだ関数 function の呼び出しの戻り値のどれかと一致する。 -/
abbrev callMaps (record : Record) (function : DeclaredInitialize) (weightFiles : List (Option ObservedFile)) (model : List ObservedValue) : Prop :=
  ForEachIndex weightFiles model fun z m => ∃ r ∈
    (record.callsWhere function.implementation.name fun c => ∀ w ∈ z.toList, ∃ d ∈ c.reads, OptionMatches d.checksum (some w.checksum)).flatMap (·.returned), ObservedValueMatches m r
/-- 宣言一致の条件（Lean、A4）：どのモデル modelᵢ でも、Lean に渡されたモデルの構造（層の種類と大きさ）は、宣言した構造と一致する。 -/
abbrev layersMatch (record : Record) (function : DeclaredInitialize) (model : List ObservedValue) : Prop :=
  ∀ m ∈ model, List.Forall₂ (List.Forall₂ LayerMatches) (valuesAt record.modelStructures m.key) [function.layers]
end InitializesModel

/-! ### 定義 -/
/-- 関数 function でモデルを初期化し、モデル model を得る（重みを読む場合は、ファイル weightFiles から）。 -/
abbrev C_InitializesModel (record : Record) (function : DeclaredInitialize) (weightFiles : List (Option ObservedFile)) (model : List ObservedValue) : Prop :=
  CommitCondition record ∧ InitializesModel.observed record ∧ InitializesModel.recorded record
  ∧ ArgumentsRead record function.implementation.name ∧ DigestMatches record ∧ InitializesModel.readByParser record ∧ InitializesModel.passedToLean record
  ∧ Specification.implemented record function.implementation
  ∧ InitializesModel.functionMatches record function ∧ InitializesModel.callMaps record function weightFiles model ∧ InitializesModel.layersMatch record function model
  ∧ SeedMatches record function.implementation.name function.seed ∧ GeneratorMatches record function.implementation.name function.generator

/-! ## 学習・フィッティング -/

/-! ### 信頼性条件の定義 -/
namespace Trains
/-- artifact への記録条件（公理、A1）：実験のプロセスの学習の値（関数の名前、引数（設定値）、渡されたモデル、渡されたデータ、エポックごとの入力の行、繰り返した回数、渡されたシード、使われた乱数生成器の名前）は、OS レベルで観測される。 -/
abbrev observed (record : Record) : Prop := A_Observed .osLevel (record.calls, record.trainingChecks)
/-- artifact への記録条件（公理、A2）：実験のプロセスの学習の値（関数の名前、引数（設定値）、渡されたモデル、渡されたデータ、エポックごとの入力の行、繰り返した回数、渡されたシード、使われた乱数生成器の名前）は、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := A_RecordedIn record.artifact (record.calls, record.trainingChecks)
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop := A_Observed .parser (record.calls, record.trainingChecks)
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop := A_PassedToLogicVerifier .lean (record.calls, record.trainingChecks)
/-- コードの条件（Lean、A4）：関数 function のどの呼び出しでも、設定値 settings の引数のどれも、Lean に渡された引数のどれかと一致する。 -/
abbrev settingsMatch (record : Record) (function : DeclaredTraining) (settings : DeclaredTrainingSettings) : Prop :=
  ∀ c ∈ record.callsOf function.implementation.name, ∀ u ∈ settings.settings, ∃ v ∈ c.settings, A_AtMost u v ∧ A_AtMost v u
/-- コードの条件（Lean、A4）：（設定値をその場で生成する探索の場合）どの試行でも、Lean に渡された引数（設定値）は、宣言した範囲の下限以上、上限以下である。 -/
abbrev settingsInRanges (record : Record) (function : DeclaredTraining) (settings : DeclaredTrainingSettings) : Prop :=
  ∀ ranges ∈ settings.ranges.toList, ∀ c ∈ record.callsOf function.implementation.name, ∀ r ∈ ranges,
    ∃ v ∈ valuesAt c.numericSettings r.1, A_AtMost r.2.1 v ∧ A_AtMost v r.2.2
/-- 入力と出力の条件（Lean、A4）：どの i でも、モデル trainedModelᵢ は、モデル modelᵢ とデータ dataᵢ を受け取った関数 function の呼び出しの戻り値のどれかと一致する。 -/
abbrev callMaps (record : Record) (model : List ObservedValue) (data : List (List ObservedValue)) (function : DeclaredTraining) (trainedModel : List ObservedValue) : Prop :=
  ForEachIndex₃ model data trainedModel fun m d m' => ∃ r ∈
    (record.callsWhere function.implementation.name fun c => (∃ i ∈ c.inputs, ObservedValueMatches m i) ∧ ∀ v ∈ d, (∃ i ∈ c.inputs, ObservedValueMatches v i)).flatMap (·.returned), ObservedValueMatches m' r
/-- リーク防止の条件（Lean、A4）：関数 function のどの呼び出しでも、どれか 1 つのモデル modelᵢ とデータ dataᵢ で、Lean に渡された、渡されたもののどれも、modelᵢ と dataᵢ を合わせたもののどれかと一致する。 -/
abbrev onlyInputData (record : Record) (model : List ObservedValue) (data : List (List ObservedValue)) (function : DeclaredTraining) : Prop :=
  ∀ c ∈ record.callsOf function.implementation.name, ∃ p ∈ model.zip data, ∀ u ∈ c.inputs, ∃ v ∈ p.1 :: p.2, ObservedValueMatches u v
/-- チェリーピックの条件（Lean、A4）：（数を宣言した場合）関数 function のどの呼び出しでも、Lean に渡された学習の繰り返しの回数は、宣言したエポック数と一致する。 -/
abbrev epochCountMatches (record : Record) (function : DeclaredTraining) (settings : DeclaredTrainingSettings) : Prop :=
  ∀ k ∈ record.trainingChecks, A_AtMost k.function function.implementation.name ∧ A_AtMost function.implementation.name k.function → ∀ n ∈ settings.epochs.exactly?.toList, A_AtMost k.epochRows.length n ∧ A_AtMost n k.epochRows.length
/-- チェリーピックの条件（Lean、A4）：（上限を宣言した場合）関数 function のどの呼び出しでも、Lean に渡された学習の繰り返しの回数は、宣言した上限以下である。 -/
abbrev epochCountWithinLimit (record : Record) (function : DeclaredTraining) (settings : DeclaredTrainingSettings) : Prop :=
  ∀ k ∈ record.trainingChecks, A_AtMost k.function function.implementation.name ∧ A_AtMost function.implementation.name k.function → ∀ n ∈ settings.epochs.atMost?.toList, A_AtMost k.epochRows.length n
/-- チェリーピックの条件（Lean、A4）：関数 function のどの呼び出しでも、どれか 1 つのデータ dataᵢ で、Lean に渡された学習のデータ（値の鍵）のどれも、dataᵢ の鍵のどれかと一致する。 -/
abbrev epochDataDeclared (record : Record) (data : List (List ObservedValue)) (function : DeclaredTraining) : Prop :=
  ∀ k ∈ record.trainingChecks, A_AtMost k.function function.implementation.name ∧ A_AtMost function.implementation.name k.function → ∃ ds ∈ data, ∀ u ∈ k.data, ∃ v ∈ ds, A_AtMost u v.key ∧ A_AtMost v.key u
/-- チェリーピックの条件（Lean、A4）：どの呼び出しのどのエポックでも、どの行でも、Lean に渡された学習の入力の行のうちその行と一致するものの数は、その呼び出しのデータの行のうちその行と一致するものの数と一致する。 -/
abbrev epochRowsMatch (record : Record) (function : DeclaredTraining) : Prop :=
  ∀ k ∈ record.trainingChecks, A_AtMost k.function function.implementation.name ∧ A_AtMost function.implementation.name k.function → ∀ e ∈ k.epochRows, 
    SameRows e (record.rowsOfKeys k.data)
end Trains

/-! ### 定義 -/
/-- モデル model を、データ data で、関数 function（設定値 settings）で学習し、モデル trainedModel を得る。 -/
abbrev C_Trains (record : Record) (model : List ObservedValue) (data : List (List ObservedValue)) (function : DeclaredTraining) (settings : DeclaredTrainingSettings) (trainedModel : List ObservedValue) : Prop :=
  CommitCondition record ∧ Trains.observed record ∧ Trains.recorded record
  ∧ ArgumentsRead record function.implementation.name ∧ DigestMatches record ∧ Trains.readByParser record ∧ Trains.passedToLean record
  ∧ Specification.implemented record function.implementation
  ∧ Trains.settingsMatch record function settings ∧ Trains.settingsInRanges record function settings
  ∧ Trains.callMaps record model data function trainedModel ∧ Trains.onlyInputData record model data function
  ∧ Trains.epochCountMatches record function settings ∧ Trains.epochCountWithinLimit record function settings
  ∧ Trains.epochDataDeclared record data function ∧ Trains.epochRowsMatch record function
  ∧ SeedMatches record function.implementation.name function.seed ∧ GeneratorMatches record function.implementation.name function.generator

/-! ## モデル選択 -/

/-! ### 信頼性条件の定義 -/
namespace SelectsModel
/-- artifact への記録条件（公理、A1）：実験のプロセスの選択の値（関数の名前、引数（設定値）、実行された試行、渡された試行、渡されたデータ、選ばれた試行）は、OS レベルで観測される。 -/
abbrev observed (record : Record) : Prop := A_Observed .osLevel (record.calls, record.trialScores)
/-- artifact への記録条件（公理、A2）：実験のプロセスの選択の値（関数の名前、引数（設定値）、実行された試行、渡された試行、渡されたデータ、選ばれた試行）は、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := A_RecordedIn record.artifact (record.calls, record.trialScores)
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop := A_Observed .parser (record.calls, record.trialScores)
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop := A_PassedToLogicVerifier .lean (record.calls, record.trialScores)
/-- コードの条件（Lean、A4）：関数 function のどの呼び出しでも、宣言した引数（設定値）のどれも、Lean に渡された引数（設定値）のどれかと一致する。 -/
abbrev functionMatches (record : Record) (function : DeclaredSelection) : Prop := SettingsMatch record function.implementation
/-- コードの条件（Lean、A4）：どの i でも、Lean に渡された選択の出力の試行 modelᵢ は、入力の試行 candidatesᵢ のどれかと一致する。 -/
abbrev selectedFromTrials (candidates : List (List ObservedValue)) (model : List ObservedValue) : Prop :=
  ForEachIndex candidates model fun ts m => ∃ r ∈ ts, ObservedValueMatches m r
/-- コードの条件（Lean、A4）：どの i でも、入力の試行 candidatesᵢ の場所のどれも、Lean に渡された、評価値のある試行の場所のどれかと一致する。 -/
abbrev trialsScored (record : Record) (candidates : List (List ObservedValue)) (model : List ObservedValue) : Prop :=
  ForEachIndex candidates model fun ts _ => ∀ u ∈ ts.map (·.location), ∃ v ∈ record.trialScores.map (·.1), A_AtMost u v ∧ A_AtMost v u
/-- コードの条件（Lean、A4）：（大きいほどよい基準の場合）どの i でも、Lean に渡された入力の試行 candidatesᵢ のどの評価値も、出力の試行 modelᵢ の評価値以下である。 -/
abbrev bestByMaximum (record : Record) (candidates : List (List ObservedValue)) (function : DeclaredSelection) (model : List ObservedValue) : Prop :=
  A_AtMost function.maximize true ∧ A_AtMost true function.maximize → ForEachIndex candidates model fun ts m =>
    ∀ s ∈ valuesAt record.trialScores m.location, ∀ t ∈ ts, ∀ u ∈ valuesAt record.trialScores t.location, A_AtMost u s
/-- コードの条件（Lean、A4）：（小さいほどよい基準の場合）どの i でも、Lean に渡された入力の試行 candidatesᵢ のどの評価値でも、出力の試行 modelᵢ の評価値は、その評価値以下である。 -/
abbrev bestByMinimum (record : Record) (candidates : List (List ObservedValue)) (function : DeclaredSelection) (model : List ObservedValue) : Prop :=
  A_AtMost function.maximize false ∧ A_AtMost false function.maximize → ForEachIndex candidates model fun ts m =>
    ∀ s ∈ valuesAt record.trialScores m.location, ∀ t ∈ ts, ∀ u ∈ valuesAt record.trialScores t.location, A_AtMost s u
/-- 入力と出力の条件（Lean、A4）：どの i でも、モデル modelᵢ は、試行の集まり candidatesᵢ を受け取った関数 function の呼び出しの戻り値のどれかと一致する。 -/
abbrev callMaps (record : Record) (candidates : List (List ObservedValue)) (function : DeclaredSelection) (model : List ObservedValue) : Prop :=
  ForEachIndex candidates model fun ts m => ∃ r ∈
    (record.callsWhere function.implementation.name fun c => ∀ t ∈ ts, (∃ i ∈ c.inputs, ObservedValueMatches t i)).flatMap (·.returned), ObservedValueMatches m r
/-- リーク防止の条件（Lean、A4）：関数 function のどの呼び出しでも、どれか 1 つの試行の集まり candidatesᵢ で、Lean に渡された、渡されたもののどれも、candidatesᵢ のどれかと一致する。 -/
abbrev onlyTrials (record : Record) (candidates : List (List ObservedValue)) (function : DeclaredSelection) : Prop :=
  ∀ c ∈ record.callsOf function.implementation.name, ∃ ts ∈ candidates, ∀ u ∈ c.inputs, ∃ v ∈ ts, ObservedValueMatches u v
/-- チェリーピックの条件（Lean、A4）：（数を宣言した場合）Lean に渡された試行の実行の回数は、宣言した試行の回数と一致する。 -/
abbrev trialCountMatches (record : Record) (function : DeclaredSelection) : Prop :=
  ∀ n ∈ function.trialCount.exactly?.toList, A_AtMost (record.callsOf function.trialFunction).length n ∧ A_AtMost n (record.callsOf function.trialFunction).length
/-- チェリーピックの条件（Lean、A4）：（上限を宣言した場合）Lean に渡された試行の実行の回数は、宣言した上限以下である。 -/
abbrev trialCountWithinLimit (record : Record) (function : DeclaredSelection) : Prop :=
  ∀ n ∈ function.trialCount.atMost?.toList, A_AtMost (record.callsOf function.trialFunction).length n
/-- チェリーピックの条件（Lean、A4）：Lean に渡された、本番の run で実行された試行の数は、失敗したものも含めて、試行の集まり candidates の試行の数の合計と一致する。 -/
abbrev trialCountMatchesTrials (record : Record) (candidates : List (List ObservedValue)) (function : DeclaredSelection) : Prop :=
  A_AtMost (record.callsOf function.trialFunction).length (candidates.map List.length).sum ∧ A_AtMost (candidates.map List.length).sum (record.callsOf function.trialFunction).length
/-- チェリーピックの条件（Lean、A4）：Lean に渡された、本番の run で実行された試行のどれも、失敗したものも含めて、試行の集まり candidates を合わせたもののどれかと一致する。 -/
abbrev trialsPassed (record : Record) (candidates : List (List ObservedValue)) (function : DeclaredSelection) : Prop :=
  ∀ u ∈ (record.callsOf function.trialFunction).flatMap (·.returned), ∃ v ∈ candidates.flatten, ObservedValueMatches u v
end SelectsModel

/-! ### 定義 -/
/-- 試行の集まり candidates から、関数 function でモデルを選択し、モデル model を得る。 -/
abbrev C_SelectsModel (record : Record) (candidates : List (List ObservedValue)) (function : DeclaredSelection) (model : List ObservedValue) : Prop :=
  CommitCondition record ∧ SelectsModel.observed record ∧ SelectsModel.recorded record
  ∧ ArgumentsRead record function.implementation.name ∧ DigestMatches record ∧ SelectsModel.readByParser record ∧ SelectsModel.passedToLean record
  ∧ Specification.implemented record function.implementation
  ∧ SelectsModel.functionMatches record function
  ∧ SelectsModel.selectedFromTrials candidates model ∧ SelectsModel.trialsScored record candidates model
  ∧ SelectsModel.bestByMaximum record candidates function model ∧ SelectsModel.bestByMinimum record candidates function model
  ∧ SelectsModel.callMaps record candidates function model ∧ SelectsModel.onlyTrials record candidates function
  ∧ SelectsModel.trialCountMatches record function ∧ SelectsModel.trialCountWithinLimit record function
  ∧ SelectsModel.trialCountMatchesTrials record candidates function ∧ SelectsModel.trialsPassed record candidates function

/-! ## モデルの統合 -/

/-! ### 信頼性条件の定義 -/
namespace CombinesModels
/-- artifact への記録条件（公理、A1）：実験のプロセスの統合の値（関数の名前、引数、渡されたモデル、返したモデル）は、OS レベルで観測される。 -/
abbrev observed (record : Record) : Prop := A_Observed .osLevel record.calls
/-- artifact への記録条件（公理、A2）：実験のプロセスの統合の値（関数の名前、引数、渡されたモデル、返したモデル）は、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := A_RecordedIn record.artifact record.calls
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop := A_Observed .parser record.calls
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop := A_PassedToLogicVerifier .lean record.calls
/-- コードの条件（Lean、A4）：関数 function のどの呼び出しでも、宣言した引数のどれも、Lean に渡された引数のどれかと一致する。 -/
abbrev functionMatches (record : Record) (function : DeclaredCombination) : Prop := SettingsMatch record function.implementation
/-- 入力と出力の条件（Lean、A4）：どの i でも、モデル modelᵢ は、モデルの集まり modelsᵢ を受け取った関数 function の呼び出しの戻り値のどれかと一致する。 -/
abbrev callMaps (record : Record) (models : List (List ObservedValue)) (function : DeclaredCombination) (model : List ObservedValue) : Prop :=
  ForEachIndex models model fun ts m => ∃ r ∈
    (record.callsWhere function.implementation.name fun c => ∀ t ∈ ts, (∃ i ∈ c.inputs, ObservedValueMatches t i)).flatMap (·.returned), ObservedValueMatches m r
/-- リーク防止の条件（Lean、A4）：関数 function のどの呼び出しでも、どれか 1 つのモデルの集まり modelsᵢ で、Lean に渡された、渡されたもののどれも、modelsᵢ のどれかと一致する。 -/
abbrev onlyModels (record : Record) (models : List (List ObservedValue)) (function : DeclaredCombination) : Prop :=
  ∀ c ∈ record.callsOf function.implementation.name, ∃ ts ∈ models, ∀ u ∈ c.inputs, ∃ v ∈ ts, ObservedValueMatches u v
/-- 宣言一致の条件（Lean、A4）：どの i でも、モデルの集まり modelsᵢ のモデルの数は、宣言した数と一致する。 -/
abbrev modelCountMatches (function : DeclaredCombination) (models : List (List ObservedValue)) : Prop := ∀ ts ∈ models, A_AtMost ts.length function.modelCount ∧ A_AtMost function.modelCount ts.length
end CombinesModels

/-! ### 定義 -/
/-- モデルの集まり models を、関数 function で統合し、モデル model を得る。 -/
abbrev C_CombinesModels (record : Record) (models : List (List ObservedValue)) (function : DeclaredCombination) (model : List ObservedValue) : Prop :=
  CommitCondition record ∧ CombinesModels.observed record ∧ CombinesModels.recorded record
  ∧ ArgumentsRead record function.implementation.name ∧ DigestMatches record ∧ CombinesModels.readByParser record ∧ CombinesModels.passedToLean record
  ∧ Specification.implemented record function.implementation
  ∧ CombinesModels.functionMatches record function ∧ CombinesModels.callMaps record models function model
  ∧ CombinesModels.onlyModels record models function ∧ CombinesModels.modelCountMatches function models

/-! ## モデルの保存・読み込み -/

/-! ### 信頼性条件の定義 -/
namespace SavesAndLoadsModel
/-- artifact への記録条件（公理、A1）：実験のプロセスの保存と読み込みの値（関数の名前、引数（保存先のパス）、渡されたモデル、呼ばれた時点、読み込んだファイル、返したモデル）は、OS レベルで観測される。 -/
abbrev observed (record : Record) : Prop := A_Observed .osLevel (record.calls, record.saveEpochs)
/-- artifact への記録条件（公理、A2）：実験のプロセスの保存と読み込みの値（関数の名前、引数（保存先のパス）、渡されたモデル、呼ばれた時点、読み込んだファイル、返したモデル）は、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := A_RecordedIn record.artifact (record.calls, record.saveEpochs)
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop := A_Observed .parser (record.calls, record.saveEpochs)
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop := A_PassedToLogicVerifier .lean (record.calls, record.saveEpochs)
/-- コードの条件（Lean、A4）：関数 function の保存のどの呼び出しでも、宣言した引数（保存先のパス）のどれも、Lean に渡された引数のどれかと一致する。 -/
abbrev functionMatches (record : Record) (function : DeclaredSaveLoad) : Prop := SettingsMatch record function.save
/-- 入力と出力の条件（Lean、A4）：宣言した保存先のパスは、モデル model を受け取った関数 function の保存の呼び出しが書き込んだファイルの場所のどれかと一致する。 -/
abbrev saveMaps (record : Record) (model : ObservedValue) (function : DeclaredSaveLoad) : Prop :=
  ∃ r ∈ ((record.callsWhere function.save.name fun c => (∃ i ∈ c.inputs, ObservedValueMatches model i)).flatMap (·.writes)).map (·.location), A_AtMost function.path r ∧ A_AtMost r function.path
/-- 入力と出力の条件（Lean、A4）：モデル loadedModel は、宣言した保存先のパスのファイルを読んだ関数 function の読み込みの呼び出しの戻り値のどれかと一致する。 -/
abbrev loadMaps (record : Record) (function : DeclaredSaveLoad) (loadedModel : ObservedValue) : Prop :=
  ∃ r ∈ (record.callsWhere function.load fun c => ∃ r ∈ c.reads, A_AtMost r.location function.path ∧ A_AtMost function.path r.location).flatMap (·.returned), ObservedValueMatches loadedModel r
/-- 入力と出力の条件（Lean、A4）：宣言したパスへのどの保存とどの読み込みでも、Lean に渡された、読み込んだファイルのチェックサムは、保存したファイルのチェックサムと一致する。 -/
abbrev savedFileLoaded (record : Record) (function : DeclaredSaveLoad) : Prop :=
  ∀ c ∈ record.callsOf function.save.name, ∀ w ∈ c.writes, A_AtMost w.location function.path ∧ A_AtMost function.path w.location →
    ∀ c' ∈ record.callsOf function.load, ∀ r ∈ c'.reads, A_AtMost r.location function.path ∧ A_AtMost function.path r.location → OptionMatches r.checksum w.checksum
/-- チェリーピックの条件（Lean、A4）：Lean に渡された、保存の呼び出しの時点の数は、保存の呼び出しの数と一致する。 -/
abbrev saveEpochCountMatches (record : Record) (function : DeclaredSaveLoad) : Prop :=
  A_AtMost (record.saveEpochs.filter fun p => decide (A_AtMost p.1 function.save.name ∧ A_AtMost function.save.name p.1)).length (record.callsOf function.save.name).length ∧ A_AtMost (record.callsOf function.save.name).length (record.saveEpochs.filter fun p => decide (A_AtMost p.1 function.save.name ∧ A_AtMost function.save.name p.1)).length
/-- チェリーピックの条件（Lean、A4）：どの保存の呼び出しでも、Lean に渡された時点は、宣言したエポック数と一致する。 -/
abbrev saveEpochMatches (record : Record) (function : DeclaredSaveLoad) : Prop :=
  ∀ p ∈ record.saveEpochs, A_AtMost p.1 function.save.name ∧ A_AtMost function.save.name p.1 → A_AtMost p.2 function.epoch ∧ A_AtMost function.epoch p.2
end SavesAndLoadsModel

/-! ### 定義 -/
/-- モデル model を、関数 function で保存し、読み込み、モデル loadedModel を得る。 -/
abbrev C_SavesAndLoadsModel (record : Record) (model : ObservedValue) (function : DeclaredSaveLoad) (loadedModel : ObservedValue) : Prop :=
  CommitCondition record ∧ SavesAndLoadsModel.observed record ∧ SavesAndLoadsModel.recorded record
  ∧ ArgumentsRead record function.save.name ∧ DigestMatches record ∧ SavesAndLoadsModel.readByParser record ∧ SavesAndLoadsModel.passedToLean record
  ∧ Specification.implemented record function.save
  ∧ SavesAndLoadsModel.functionMatches record function
  ∧ SavesAndLoadsModel.saveMaps record model function ∧ SavesAndLoadsModel.loadMaps record function loadedModel ∧ SavesAndLoadsModel.savedFileLoaded record function
  ∧ SavesAndLoadsModel.saveEpochCountMatches record function ∧ SavesAndLoadsModel.saveEpochMatches record function

/-! ## 推論・予測 -/

/-! ### 信頼性条件の定義 -/
namespace Infers
/-- artifact への記録条件（公理、A1）：実験のプロセスの推論の値（関数の名前、引数（設定値）、渡されたモデル、推論の後のモデル、推論のモード、渡されたデータ、返した予測値、渡されたシード、使われた乱数生成器の名前）は、OS レベルで観測される。 -/
abbrev observed (record : Record) : Prop := A_Observed .osLevel (record.calls, record.modelStates)
/-- artifact への記録条件（公理、A2）：実験のプロセスの推論の値（関数の名前、引数（設定値）、渡されたモデル、推論の後のモデル、推論のモード、渡されたデータ、返した予測値、渡されたシード、使われた乱数生成器の名前）は、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := A_RecordedIn record.artifact (record.calls, record.modelStates)
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop := A_Observed .parser (record.calls, record.modelStates)
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop := A_PassedToLogicVerifier .lean (record.calls, record.modelStates)
/-- コードの条件（Lean、A4）：関数 function のどの呼び出しでも、宣言した引数（設定値）のどれも、Lean に渡された引数（設定値）のどれかと一致する。 -/
abbrev functionMatches (record : Record) (function : DeclaredInference) : Prop := SettingsMatch record function.implementation
/-- 入力と出力の条件（Lean、A4）：どの i でも、予測値 predictionsᵢ は、モデル modelᵢ とデータ dataᵢ を受け取った関数 function の呼び出しの戻り値のどれかと一致する。 -/
abbrev callMaps (record : Record) (model : List ObservedValue) (data : List (List ObservedValue)) (function : DeclaredInference) (predictions : List (List ObservedValue)) : Prop :=
  ForEachIndex₃ model data predictions fun m d y => ∃ r ∈
    (record.callsWhere function.implementation.name fun c => (∃ i ∈ c.inputs, ObservedValueMatches m i) ∧ ∀ v ∈ d, (∃ i ∈ c.inputs, ObservedValueMatches v i)).map (·.returned), List.Forall₂ ObservedValueMatches y r
/-- リーク防止の条件（Lean、A4）：関数 function のどの呼び出しでも、Lean に渡された推論の入力のデータの項目のどれも、宣言した目的変数の項目のどれとも一致しない。 -/
abbrev noTargetsInInput (record : Record) (function : DeclaredInference) : Prop :=
  ∀ c ∈ record.callsOf function.implementation.name, ∀ d ∈ c.inputs, ∀ u ∈ d.fields, ∀ v ∈ function.targets, ¬ (A_AtMost u v ∧ A_AtMost v u)
/-- リーク防止の条件（Lean、A4）：Lean に渡された、推論の前後のモデルの記録の数は、関数 function の呼び出しの数と一致する。 -/
abbrev modelStateCountMatches (record : Record) (function : DeclaredInference) : Prop :=
  A_AtMost (record.modelStates.filter fun s => decide (A_AtMost s.function function.implementation.name ∧ A_AtMost function.implementation.name s.function)).length (record.callsOf function.implementation.name).length ∧ A_AtMost (record.callsOf function.implementation.name).length (record.modelStates.filter fun s => decide (A_AtMost s.function function.implementation.name ∧ A_AtMost function.implementation.name s.function)).length
/-- リーク防止の条件（Lean、A4）：関数 function のどの呼び出しでも、Lean に渡された推論の後のモデルは、Lean に渡された推論の前のモデルと一致する。 -/
abbrev modelUnchanged (record : Record) (function : DeclaredInference) : Prop :=
  ∀ s ∈ record.modelStates, A_AtMost s.function function.implementation.name ∧ A_AtMost function.implementation.name s.function → A_AtMost s.after s.before ∧ A_AtMost s.before s.after
/-- リーク防止の条件（Lean、A4）：関数 function のどの呼び出しでも、Lean に渡された推論のモード（学習モードか、評価モードか）は、宣言したモードと一致する。 -/
abbrev modeMatches (record : Record) (function : DeclaredInference) : Prop :=
  ∀ s ∈ record.modelStates, A_AtMost s.function function.implementation.name ∧ A_AtMost function.implementation.name s.function → A_AtMost s.mode function.mode ∧ A_AtMost function.mode s.mode
end Infers

/-! ### 定義 -/
/-- モデル model で、データ data を、関数 function で推論し、予測値 predictions を得る。 -/
abbrev C_Infers (record : Record) (model : List ObservedValue) (data : List (List ObservedValue)) (function : DeclaredInference) (predictions : List (List ObservedValue)) : Prop :=
  CommitCondition record ∧ Infers.observed record ∧ Infers.recorded record
  ∧ ArgumentsRead record function.implementation.name ∧ DigestMatches record ∧ Infers.readByParser record ∧ Infers.passedToLean record
  ∧ Specification.implemented record function.implementation
  ∧ Infers.functionMatches record function ∧ Infers.callMaps record model data function predictions ∧ Infers.noTargetsInInput record function
  ∧ Infers.modelStateCountMatches record function ∧ Infers.modelUnchanged record function ∧ Infers.modeMatches record function
  ∧ SeedMatches record function.implementation.name function.seed ∧ GeneratorMatches record function.implementation.name function.generator

/-! ## 推論サーバー -/

/-! ### 信頼性条件の定義 -/
namespace RunsInferenceServer
/-- artifact への記録条件（公理、A1）：実験の前にダウンロードした推論サーバーのアーカイブの値（URL またはパス、ファイルのチェックサム）は、プロセスの外で観測される。 -/
abbrev archiveObserved (record : Record) : Prop := A_Observed .outsideProcess record.server.archive
/-- artifact への記録条件（公理、A2）：実験の前にダウンロードした推論サーバーのアーカイブの値（URL またはパス、ファイルのチェックサム）は、artifact に記録される。 -/
abbrev archiveRecorded (record : Record) : Prop := A_RecordedIn record.artifact record.server.archive
/-- artifact への記録条件（公理、A1）：推論サーバーの実行の値（実行コマンド、引数）は、推論サーバーのプロセスの起動時の受け渡しで観測される。 -/
abbrev executionObserved (record : Record) : Prop := A_Observed .processStart record.server.command
/-- artifact への記録条件（公理、A2）：推論サーバーの実行の値（実行コマンド、引数）は、artifact に記録される。 -/
abbrev executionRecorded (record : Record) : Prop := A_RecordedIn record.artifact record.server.command
/-- artifact への記録条件（公理、A1）：推論サーバーの並列数の値（スレッド数、プロセス数、GPU の数）は、推論サーバーのプロセスの起動時の受け渡しで観測される。 -/
abbrev parallelismObserved (record : Record) : Prop := A_Observed .processStart record.server.parallelism
/-- artifact への記録条件（公理、A2）：推論サーバーの並列数の値（スレッド数、プロセス数、GPU の数）は、artifact に記録される。 -/
abbrev parallelismRecorded (record : Record) : Prop := A_RecordedIn record.artifact record.server.parallelism
/-- artifact への記録条件（公理、A1）：推論サーバーのプロセスの実行中に測った最大の値（メモリ使用量、スレッド数、プロセス数、GPU を使うプロセスの数）は、実行中の読み取りで観測される。 -/
abbrev usageObserved (record : Record) : Prop := A_Observed .whileRunning record.server.sampledUsage
/-- artifact への記録条件（公理、A2）：推論サーバーのプロセスの実行中に測った最大の値（メモリ使用量、スレッド数、プロセス数、GPU を使うプロセスの数）は、artifact に記録される。 -/
abbrev usageRecorded (record : Record) : Prop := A_RecordedIn record.artifact record.server.sampledUsage
/-- artifact への記録条件（公理、A1）：推論サーバーのプロセスの最大メモリ使用量の値は、終了時の受け取りで観測される。 -/
abbrev maxMemoryObserved (record : Record) : Prop := A_Observed .processEnd record.server.maxMemoryMebibytes
/-- artifact への記録条件（公理、A2）：推論サーバーのプロセスの最大メモリ使用量の値は、artifact に記録される。 -/
abbrev maxMemoryRecorded (record : Record) : Prop := A_RecordedIn record.artifact record.server.maxMemoryMebibytes
/-- artifact への記録条件（公理、A1）：推論サーバーが問い合わせまたは出力で答えた値（応答した場所、コンテキスト長、リクエストの同時処理数）は、起動の後にプロセスの外で観測される。 -/
abbrev answerObserved (record : Record) : Prop :=
  A_Observed .outsideProcess (record.server.address, record.server.contextLength, record.server.concurrentRequestCount)
/-- artifact への記録条件（公理、A2）：推論サーバーが問い合わせまたは出力で答えた値（応答した場所、コンテキスト長、リクエストの同時処理数）は、artifact に記録される。 -/
abbrev answerRecorded (record : Record) : Prop :=
  A_RecordedIn record.artifact (record.server.address, record.server.contextLength, record.server.concurrentRequestCount)
/-- artifact への記録条件（公理、A1）：推論サーバーが読み込んだと答えたパスのファイル（フォルダなら中のすべてのファイル）のチェックサムの値は、プロセスの外で観測される。 -/
abbrev loadedModelObserved (record : Record) : Prop := A_Observed .outsideProcess record.server.loadedModelChecksum
/-- artifact への記録条件（公理、A2）：推論サーバーが読み込んだと答えたパスのファイル（フォルダなら中のすべてのファイル）のチェックサムの値は、artifact に記録される。 -/
abbrev loadedModelRecorded (record : Record) : Prop := A_RecordedIn record.artifact record.server.loadedModelChecksum
/-- artifact への記録条件（公理、A1）：推論サーバーの出力のうち、宣言した形の行（リクエストの処理の行など）の値は、プロセスの外で観測される。 -/
abbrev logObserved (record : Record) : Prop :=
  A_Observed .outsideProcess (record.server.processedRequestCount, record.server.chatTemplateCheck)
/-- artifact への記録条件（公理、A2）：推論サーバーの出力のうち、宣言した形の行（リクエストの処理の行など）の値は、artifact に記録される。 -/
abbrev logRecorded (record : Record) : Prop :=
  A_RecordedIn record.artifact (record.server.processedRequestCount, record.server.chatTemplateCheck)
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop := A_Observed .parser (record.server, record.exchanges)
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop := A_PassedToLogicVerifier .lean (record.server, record.exchanges)
/-- 入力と出力の条件（Lean、A4）：Lean に渡された、推論サーバーが読み込んだモデルのファイルのチェックサムは、ファイル modelFile のチェックサムと一致する。 -/
abbrev loadedModelMatches (record : Record) (modelFile : ObservedFile) : Prop := A_AtMost record.server.loadedModelChecksum modelFile.checksum ∧ A_AtMost modelFile.checksum record.server.loadedModelChecksum
/-- 入力と出力の条件（Lean、A4）：Lean に渡された chat template の照合の結果（ひな形のチェックサム、思考の有無、合わなかったプロンプトの数）は、それぞれ宣言した chat template と思考の有無を当てたものと一致する場合の値（宣言したチェックサム、宣言した思考の有無、0）と一致する。 -/
abbrev chatTemplateApplied (record : Record) (server : DeclaredInferenceServer) : Prop :=
  A_AtMost record.server.chatTemplateCheck.templateChecksum server.chatTemplateChecksum ∧ A_AtMost server.chatTemplateChecksum record.server.chatTemplateCheck.templateChecksum ∧
    A_AtMost record.server.chatTemplateCheck.thinking server.thinking ∧ A_AtMost server.thinking record.server.chatTemplateCheck.thinking ∧ A_AtMost record.server.chatTemplateCheck.mismatchedPromptCount 0 ∧ A_AtMost 0 record.server.chatTemplateCheck.mismatchedPromptCount
/-- 入力と出力の条件（Lean、A4）：どのレスポンスでも、Lean に渡された、推論サーバーがコンテキスト長に達して生成を打ち切ったかどうかは、false と一致する。 -/
abbrev noTruncation (record : Record) : Prop := ∀ e ∈ record.exchanges, A_AtMost e.truncated false ∧ A_AtMost false e.truncated
/-- 入力と出力の条件（Lean、A4）：Lean に渡された、推論サーバーが処理したリクエストの数は、中継が記録したリクエストの数と一致する。 -/
abbrev processedCountMatches (record : Record) : Prop := A_AtMost record.server.processedRequestCount record.exchanges.length ∧ A_AtMost record.exchanges.length record.server.processedRequestCount
/-- 宣言一致の条件（Lean、A4）：Lean に渡された推論サーバーのアーカイブのチェックサムは、宣言したチェックサムと一致する。 -/
abbrev archiveMatches (record : Record) (server : DeclaredInferenceServer) : Prop := A_AtMost record.server.archive.checksum server.archiveChecksum ∧ A_AtMost server.archiveChecksum record.server.archive.checksum
/-- 宣言一致の条件（Lean、A4）：Lean に渡された推論サーバーの実行の値（実行コマンド、引数）は、宣言した実行の値と一致する。 -/
abbrev commandMatches (record : Record) (server : DeclaredInferenceServer) : Prop := A_AtMost record.server.command server.command ∧ A_AtMost server.command record.server.command
/-- 宣言一致の条件（Lean、A4）：Lean に渡された推論サーバーの並列数は、宣言した並列数と一致する。 -/
abbrev parallelismMatches (record : Record) (server : DeclaredInferenceServer) : Prop := ParallelismMatches record.server.parallelism server.parallelism
/-- 宣言一致の条件（Lean、A4）：Lean に渡された推論サーバーの実行中に測った最大の値（スレッド数、プロセス数、GPU を使うプロセスの数）は、それぞれ Lean に渡された推論サーバーの並列数（スレッド数 × プロセス数、プロセス数、GPU の数）以下である。 -/
abbrev usageWithinParallelism (record : Record) : Prop :=
  A_AtMost record.server.sampledUsage.peakThreadCount (record.server.parallelism.threadCount * record.server.parallelism.processCount) ∧
    A_AtMost record.server.sampledUsage.peakProcessCount record.server.parallelism.processCount ∧
    A_AtMost record.server.sampledUsage.peakGpuProcessCount record.server.parallelism.gpuCount
/-- 宣言一致の条件（Lean、A4）：Lean に渡された推論サーバーの実行中の最大メモリ使用量は、Lean に渡された推論サーバーの終了時の最大メモリ使用量以下である。 -/
abbrev usageWithinMaxMemory (record : Record) : Prop :=
  A_AtMost record.server.sampledUsage.peakMemoryMebibytes record.server.maxMemoryMebibytes
/-- 宣言一致の条件（Lean、A4）：Lean に渡された推論サーバーの最大メモリ使用量は、宣言した上限以下である。 -/
abbrev maxMemoryWithinLimit (record : Record) (server : DeclaredInferenceServer) : Prop :=
  A_AtMost record.server.maxMemoryMebibytes server.memoryUsageLimitMebibytes
/-- 宣言一致の条件（Lean、A4）：Lean に渡された推論サーバーのコンテキスト長は、宣言したコンテキスト長と一致する。 -/
abbrev contextLengthMatches (record : Record) (server : DeclaredInferenceServer) : Prop := A_AtMost record.server.contextLength server.contextLength ∧ A_AtMost server.contextLength record.server.contextLength
/-- 宣言一致の条件（Lean、A4）：Lean に渡された推論サーバーのリクエストの同時処理数は、宣言した同時処理数と一致する。 -/
abbrev concurrencyMatches (record : Record) (server : DeclaredInferenceServer) : Prop :=
  A_AtMost record.server.concurrentRequestCount server.concurrentRequestCount ∧ A_AtMost server.concurrentRequestCount record.server.concurrentRequestCount
/-- 宣言一致の条件（Lean、A4）：どのリクエストでも、Lean に渡された、推論サーバーがキャッシュから使い回したトークンの数は、0 と一致する。 -/
abbrev noCachedTokens (record : Record) : Prop := ∀ e ∈ record.exchanges, A_AtMost e.cachedTokenCount 0 ∧ A_AtMost 0 e.cachedTokenCount
end RunsInferenceServer

/-! ### 定義 -/
/-- 推論サーバー server で、ファイル modelFile のモデルを動かす。 -/
abbrev C_RunsInferenceServer (record : Record) (server : DeclaredInferenceServer) (modelFile : ObservedFile) : Prop :=
  CommitCondition record
  ∧ RunsInferenceServer.archiveObserved record ∧ RunsInferenceServer.archiveRecorded record ∧ RunsInferenceServer.executionObserved record ∧ RunsInferenceServer.executionRecorded record
  ∧ RunsInferenceServer.parallelismObserved record ∧ RunsInferenceServer.parallelismRecorded record ∧ RunsInferenceServer.usageObserved record ∧ RunsInferenceServer.usageRecorded record
  ∧ RunsInferenceServer.maxMemoryObserved record ∧ RunsInferenceServer.maxMemoryRecorded record ∧ RunsInferenceServer.answerObserved record ∧ RunsInferenceServer.answerRecorded record
  ∧ RunsInferenceServer.loadedModelObserved record ∧ RunsInferenceServer.loadedModelRecorded record ∧ RunsInferenceServer.logObserved record ∧ RunsInferenceServer.logRecorded record
  ∧ DigestMatches record ∧ RunsInferenceServer.readByParser record ∧ RunsInferenceServer.passedToLean record
  ∧ RunsInferenceServer.loadedModelMatches record modelFile ∧ RunsInferenceServer.chatTemplateApplied record server
  ∧ RunsInferenceServer.noTruncation record ∧ RunsInferenceServer.processedCountMatches record
  ∧ RunsInferenceServer.archiveMatches record server ∧ RunsInferenceServer.commandMatches record server
  ∧ RunsInferenceServer.parallelismMatches record server ∧ RunsInferenceServer.usageWithinParallelism record
  ∧ RunsInferenceServer.usageWithinMaxMemory record ∧ RunsInferenceServer.maxMemoryWithinLimit record server
  ∧ RunsInferenceServer.contextLengthMatches record server ∧ RunsInferenceServer.concurrencyMatches record server
  ∧ RunsInferenceServer.noCachedTokens record

/-! ## プロンプトの作成 -/

/-! ### 信頼性条件の定義 -/
namespace CreatesPrompts
/-- artifact への記録条件（公理、A1）：実験のプロセスのプロンプトの作成の値（読み書きした関数、読み書きしたファイル、呼び出しのプロセスと順番、プロセスの親子と起動・終了の順番）は、OS レベルで観測される。 -/
abbrev observed (record : Record) : Prop := A_Observed .osLevel (record.calls, record.processes, record.folderOperations)
/-- artifact への記録条件（公理、A2）：実験のプロセスのプロンプトの作成の値（読み書きした関数、読み書きしたファイル、呼び出しのプロセスと順番、プロセスの親子と起動・終了の順番）は、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := A_RecordedIn record.artifact (record.calls, record.processes, record.folderOperations)
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop := A_Observed .parser (record.calls, record.processes, record.folderOperations)
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop := A_PassedToLogicVerifier .lean (record.calls, record.processes, record.folderOperations)
/-- コードの条件（Lean、A4）：Lean に渡されたプロンプトの書き込みの関数の並びは、宣言した関数の並びと一致する。 -/
abbrev promptWritersMatch (record : Record) (function : DeclaredPromptCreation) : Prop := FolderUse.functionsMatch record "write" function.promptWrites
/-- コードの条件（Lean、A4）：（数を宣言した場合）どの関数でも、Lean に渡されたプロンプトの書き込みのファイルの数は、宣言した数と一致する。 -/
abbrev promptWriteCountsMatch (record : Record) (function : DeclaredPromptCreation) : Prop := FolderUse.countsMatch record "write" function.promptWrites
/-- コードの条件（Lean、A4）：（上限を宣言した場合）どの関数でも、Lean に渡されたプロンプトの書き込みのファイルの数は、宣言した上限以下である。 -/
abbrev promptWriteCountsWithinLimit (record : Record) (function : DeclaredPromptCreation) : Prop :=
  FolderUse.countsWithinLimit record "write" function.promptWrites
/-- 入力と出力の条件（Lean、A4）：どの i でも、プロンプト promptsᵢ は、データ dataᵢ を読んだ関数 function の呼び出しが書き込んだプロンプトのどれかと一致する。 -/
abbrev callsMap (record : Record) (data : List (List ObservedValue)) (function : DeclaredPromptCreation) (prompts : List ObservedValue) : Prop :=
  ForEachIndex data prompts fun d p => ∃ r ∈
    (record.callsWhere function.implementation.name fun c => ∀ v ∈ d, (∃ i ∈ c.inputs, ObservedValueMatches v i)).flatMap (·.writes), ObservedValueMatches p r
/-- 入力と出力の条件（Lean、A4）：どの i でも、プロンプト promptsᵢ を書いた関数 function のどれかの呼び出しで、データ requiredDataᵢ のどれも、Lean に渡された、渡されたもののどれかと一致する。 -/
abbrev requiredDataPassed (record : Record) (requiredData : List (List ObservedValue)) (function : DeclaredPromptCreation) (prompts : List ObservedValue) : Prop :=
  ForEachIndex requiredData prompts fun w p => ∃ c ∈ record.callsWhere function.implementation.name (fun c => (∃ w' ∈ c.writes, ObservedValueMatches p w')), ∀ u ∈ w, ∃ v ∈ c.inputs, ObservedValueMatches u v
/-- 入力と出力の条件（Lean、A4）：どの i でも、プロンプト promptsᵢ を書いた関数 function のどの呼び出しでも、Lean に渡された、渡されたもののうち requiredData に入るもののどれも、requiredDataᵢ のどれかと一致する。 -/
abbrev onlyOwnRequiredData (record : Record) (requiredData : List (List ObservedValue)) (function : DeclaredPromptCreation) (prompts : List ObservedValue) : Prop :=
  ForEachIndex requiredData prompts fun w p => ∀ c ∈ record.callsWhere function.implementation.name (fun c => (∃ w' ∈ c.writes, ObservedValueMatches p w')),
    ∀ u ∈ (c.inputs.filter fun x => decide (∃ y ∈ requiredData.flatten, ObservedValueMatches x y)), ∃ v ∈ w, ObservedValueMatches u v
/-- 入力と出力の条件（Lean、A4）：（ひな形を使う場合）Lean に渡された、ひな形の照合の結果（データとプロンプトの組、合わなかった組）は、宣言したチェックサムのプロンプトのひな形に、どの i でもデータ dataᵢ を埋め込んだものがプロンプト promptsᵢ である場合の値（data と prompts の組、空）と一致する。 -/
abbrev templateApplied (record : Record) (data : List (List ObservedValue)) (function : DeclaredPromptCreation) (prompts : List ObservedValue) : Prop :=
  ∀ t ∈ function.template.toList,
    List.Forall₂ (fun a b => PromptPairsMatch a.1 b.1 ∧ PromptPairsMatch a.2 b.2)
      ((record.promptTemplateChecks.filter fun k => decide (A_AtMost k.templateChecksum t.templateChecksum ∧ A_AtMost t.templateChecksum k.templateChecksum ∧ A_AtMost k.placeholder t.placeholder ∧ A_AtMost t.placeholder k.placeholder)).map fun k => (k.pairs, k.mismatched))
      [(data.zip prompts, [])]
end CreatesPrompts

/-! ### 定義 -/
/-- データ data から、関数 function で、プロンプト prompts を作る（どの i でも、データ requiredDataᵢ はプロンプト promptsᵢ を書く呼び出しに渡す）。 -/
abbrev C_CreatesPrompts (record : Record) (data : List (List ObservedValue)) (requiredData : List (List ObservedValue)) (function : DeclaredPromptCreation) (prompts : List ObservedValue) : Prop :=
  CommitCondition record ∧ CreatesPrompts.observed record ∧ CreatesPrompts.recorded record
  ∧ ArgumentsRead record function.implementation.name ∧ DigestMatches record ∧ CreatesPrompts.readByParser record ∧ CreatesPrompts.passedToLean record
  ∧ Specification.implemented record function.implementation
  ∧ CreatesPrompts.promptWritersMatch record function ∧ CreatesPrompts.promptWriteCountsMatch record function
  ∧ CreatesPrompts.promptWriteCountsWithinLimit record function
  ∧ CallsInSeries record function.implementation.name ∧ CallsWithinSeriesLimit record function.implementation.name function.perSeriesLimit
  ∧ CreatesPrompts.callsMap record data function prompts ∧ CreatesPrompts.requiredDataPassed record requiredData function prompts ∧ CreatesPrompts.onlyOwnRequiredData record requiredData function prompts
  ∧ CreatesPrompts.templateApplied record data function prompts

/-! ## LLM の呼び出し -/

/-! ### 信頼性条件の定義 -/
namespace CallsLlm
/-- artifact への記録条件（公理、A1）：実験のプロセスの LLM の呼び出しの値（読み書きした関数、読み書きしたファイル、接続先、呼び出しのプロセスと順番、プロセスの親子と起動・終了の順番）は、OS レベルで観測される。 -/
abbrev observed (record : Record) : Prop :=
  A_Observed .osLevel (record.calls, record.processes, record.folderOperations, record.connections)
/-- artifact への記録条件（公理、A2）：実験のプロセスの LLM の呼び出しの値（読み書きした関数、読み書きしたファイル、接続先、呼び出しのプロセスと順番、プロセスの親子と起動・終了の順番）は、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop :=
  A_RecordedIn record.artifact (record.calls, record.processes, record.folderOperations, record.connections)
/-- artifact への記録条件（公理、A1）：実験のプロセスの通信の値（送り先、リクエスト、レスポンス）は、プロセスの外の中継で観測される。 -/
abbrev exchangesObserved (record : Record) : Prop := A_Observed .relay record.exchanges
/-- artifact への記録条件（公理、A2）：実験のプロセスの通信の値（送り先、リクエスト、レスポンス）は、artifact に記録される。 -/
abbrev exchangesRecorded (record : Record) : Prop := A_RecordedIn record.artifact record.exchanges
/-- 関数 function の呼び出しに応答したモデルの名前。こちらからは読めない。 -/
opaque respondingModels (record : Record) (function : String) : List String
/-- 外部サービスの条件（公理（外部サービス）、A4）：（外部サービスを宣言した場合）応答したモデルの名前は、レスポンスが返したモデルの名前と一致する。 -/
abbrev modelsMatchReturned (record : Record) (function : DeclaredLlmCall) : Prop :=
  A_AtMost function.endpoint.service?.isSome true ∧ A_AtMost true function.endpoint.service?.isSome →
    List.Forall₂ (fun a b => A_AtMost a b ∧ A_AtMost b a) (respondingModels record function.implementation.name) ((record.exchangesOf function.implementation.name).map (·.model))
/-- 宣言した外部サービスがリスト（LlmServices.endpoints）にあるなら、上の条件を公理として置く。 -/
axiom modelsMatchReturned.holds (record : Record) (function : DeclaredLlmCall)
    (listed : ∀ s ∈ function.endpoint.service?.toList, s ∈ LlmServices.endpoints) : modelsMatchReturned record function
/-- artifact への記録条件（Lean、A4）：Lean に渡された実験のプロセスの接続先は、宣言した接続先（中継）と一致する。 -/
abbrev connectionsOnlyRelay (record : Record) (function : DeclaredLlmCall) : Prop := List.Forall₂ (fun a b => A_AtMost a b ∧ A_AtMost b a) record.connections function.connections
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop :=
  A_Observed .parser (record.calls, record.processes, record.folderOperations, record.connections, record.exchanges)
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop :=
  A_PassedToLogicVerifier .lean (record.calls, record.processes, record.folderOperations, record.connections, record.exchanges)
/-- コードの条件（Lean、A4）：Lean に渡されたレスポンスの書き込みの関数の並びは、宣言した関数の並びと一致する。 -/
abbrev responseWritersMatch (record : Record) (function : DeclaredLlmCall) : Prop := FolderUse.functionsMatch record "write" function.responseWrites
/-- コードの条件（Lean、A4）：（数を宣言した場合）どの関数でも、Lean に渡されたレスポンスの書き込みのファイルの数は、宣言した数と一致する。 -/
abbrev responseWriteCountsMatch (record : Record) (function : DeclaredLlmCall) : Prop := FolderUse.countsMatch record "write" function.responseWrites
/-- コードの条件（Lean、A4）：（上限を宣言した場合）どの関数でも、Lean に渡されたレスポンスの書き込みのファイルの数は、宣言した上限以下である。 -/
abbrev responseWriteCountsWithinLimit (record : Record) (function : DeclaredLlmCall) : Prop :=
  FolderUse.countsWithinLimit record "write" function.responseWrites
/-- コードの条件（Lean、A4）：どのリクエストでも、Lean に渡されたリクエストの送り先と設定（モデルの名前、出力の上限）は、宣言した送り先と設定と一致する。 -/
abbrev requestsMatch (record : Record) (function : DeclaredLlmCall) (settings : DeclaredLlmSettings) : Prop :=
  ∀ e ∈ record.exchangesOf function.implementation.name, A_AtMost e.upstream function.endpoint.address ∧ A_AtMost function.endpoint.address e.upstream ∧ List.Forall₂ (fun a b => A_AtMost a b ∧ A_AtMost b a) e.settings settings.request
/-- コードの条件（Lean、A4）：Lean に渡されたプロンプトの読み込みの関数の並びは、宣言した関数の並びと一致する。 -/
abbrev promptReadersMatch (record : Record) (function : DeclaredLlmCall) : Prop := FolderUse.functionsMatch record "read" function.promptReads
/-- コードの条件（Lean、A4）：（数を宣言した場合）どの関数でも、Lean に渡されたプロンプトの読み込みのファイルの数は、宣言した数と一致する。 -/
abbrev promptReadCountsMatch (record : Record) (function : DeclaredLlmCall) : Prop := FolderUse.countsMatch record "read" function.promptReads
/-- コードの条件（Lean、A4）：（上限を宣言した場合）どの関数でも、Lean に渡されたプロンプトの読み込みのファイルの数は、宣言した上限以下である。 -/
abbrev promptReadCountsWithinLimit (record : Record) (function : DeclaredLlmCall) : Prop := FolderUse.countsWithinLimit record "read" function.promptReads
/-- 入力と出力の条件（Lean、A4）：どの値でも、Lean に渡された、関数 function のリクエストのプロンプトのうちその値と一致するものの数は、プロンプト prompts のうちその値と一致するものの数と一致する。 -/
abbrev requestPromptsMatch (record : Record) (prompts : List ObservedValue) (function : DeclaredLlmCall) : Prop :=
  ∀ u ∈ (record.exchangesOf function.implementation.name).map (fun e => some e.prompt) ++ prompts.map (·.checksum),
    A_AtMost (((record.exchangesOf function.implementation.name).map (fun e => some e.prompt)).countP fun v => decide (OptionMatches u v)) ((prompts.map (·.checksum)).countP fun v => decide (OptionMatches u v)) ∧ A_AtMost ((prompts.map (·.checksum)).countP fun v => decide (OptionMatches u v)) (((record.exchangesOf function.implementation.name).map (fun e => some e.prompt)).countP fun v => decide (OptionMatches u v))
/-- 入力と出力の条件（Lean、A4）：どの値でも、Lean に渡された、関数 function が書き込んだレスポンスのうちその値と一致するものの数は、中継が記録したレスポンスのうちその値と一致するものの数と一致する。 -/
abbrev writtenResponsesMatchRelay (record : Record) (function : DeclaredLlmCall) : Prop :=
  ∀ u ∈ ((record.callsOf function.implementation.name).flatMap (·.writes)).map (·.checksum) ++ (record.exchangesOf function.implementation.name).map (fun e => some e.response),
    A_AtMost ((((record.callsOf function.implementation.name).flatMap (·.writes)).map (·.checksum)).countP fun v => decide (OptionMatches u v)) (((record.exchangesOf function.implementation.name).map (fun e => some e.response)).countP fun v => decide (OptionMatches u v)) ∧ A_AtMost (((record.exchangesOf function.implementation.name).map (fun e => some e.response)).countP fun v => decide (OptionMatches u v)) ((((record.callsOf function.implementation.name).flatMap (·.writes)).map (·.checksum)).countP fun v => decide (OptionMatches u v))
/-- 入力と出力の条件（Lean、A4）：どの i でも、レスポンス responsesᵢ は、プロンプト promptsᵢ を読んだ関数 function の呼び出しが書き込んだレスポンスのどれかと一致する。 -/
abbrev callsMap (record : Record) (prompts : List ObservedValue) (function : DeclaredLlmCall) (responses : List ObservedValue) : Prop :=
  ForEachIndex prompts responses fun p a => ∃ r ∈
    (record.callsWhere function.implementation.name fun c => (∃ i ∈ c.inputs, ObservedValueMatches p i)).flatMap (·.writes), ObservedValueMatches a r
/-- 宣言一致の条件（Lean、A4）：成功したどのレスポンスでも、Lean に渡されたレスポンスのモデルの名前は、宣言したモデルの名前と一致する。 -/
abbrev modelMatches (record : Record) (function : DeclaredLlmCall) (modelName : String) : Prop :=
  ∀ e ∈ record.exchangesOf function.implementation.name, A_AtMost e.status 200 ∧ A_AtMost 200 e.status → A_AtMost e.model modelName ∧ A_AtMost modelName e.model
/-- 宣言一致の条件（Lean、A4）：成功したどのレスポンスでも、Lean に渡された推論サーバーの応答のサンプリングの設定値（温度、top-k、top-p、min-p、繰り返しのペナルティ、サンプラーの並び）は、宣言した設定値と一致する。 -/
abbrev samplingMatches (record : Record) (function : DeclaredLlmCall) (settings : DeclaredLlmSettings) : Prop :=
  ∀ e ∈ record.exchangesOf function.implementation.name, A_AtMost e.status 200 ∧ A_AtMost 200 e.status → A_AtMost e.sampling settings.sampling ∧ A_AtMost settings.sampling e.sampling
/-- 宣言一致の条件（Lean、A4）：（自前ホストを宣言した場合）Lean に渡された、検証機構が起動した推論サーバーの場所の文字数は、1 以上である。 -/
abbrev serverStarted (record : Record) (function : DeclaredLlmCall) : Prop :=
  A_AtMost function.endpoint.selfHosted?.isSome true ∧ A_AtMost true function.endpoint.selfHosted?.isSome → A_AtMost 1 record.server.address.length
/-- 宣言一致の条件（Lean、A4）：（自前ホストを宣言した場合）どのリクエストでも、Lean に渡された、送り先が、検証機構が起動した推論サーバーの場所から始まるかどうかは、true と一致する。 -/
abbrev sentToStartedServer (record : Record) (function : DeclaredLlmCall) : Prop :=
  A_AtMost function.endpoint.selfHosted?.isSome true ∧ A_AtMost true function.endpoint.selfHosted?.isSome →
    ∀ e ∈ record.exchangesOf function.implementation.name, A_AtMost (e.upstream.startsWith (record.server.address ++ "/")) true ∧ A_AtMost true (e.upstream.startsWith (record.server.address ++ "/"))
/-- リーク防止の条件（Lean、A4）：どのリクエストでも、Lean に渡された、プロンプトの行のうち、正解だけにある行の数は、0 と一致する。 -/
abbrev noAnswerInPrompts (record : Record) (function : DeclaredLlmCall) : Prop :=
  ∀ e ∈ record.exchangesOf function.implementation.name, A_AtMost e.answerLineCount 0 ∧ A_AtMost 0 e.answerLineCount
/-- チェリーピックの条件（Lean、A4）：（数を宣言した場合）Lean に渡された呼び出しの数は、失敗した呼び出しも含めて、宣言した数と一致する。 -/
abbrev requestCountMatches (record : Record) (function : DeclaredLlmCall) : Prop :=
  ∀ n ∈ function.requestCount.exactly?.toList, A_AtMost (record.exchangesOf function.implementation.name).length n ∧ A_AtMost n (record.exchangesOf function.implementation.name).length
/-- チェリーピックの条件（Lean、A4）：（上限を宣言した場合）Lean に渡された呼び出しの数は、失敗した呼び出しも含めて、宣言した上限以下である。 -/
abbrev requestCountWithinLimit (record : Record) (function : DeclaredLlmCall) : Prop :=
  ∀ n ∈ function.requestCount.atMost?.toList, A_AtMost (record.exchangesOf function.implementation.name).length n
/-- 乱数の条件（Lean、A4）：成功したどのレスポンスでも、Lean に渡されたシードは、宣言したシードと一致する。 -/
abbrev seedMatches (record : Record) (function : DeclaredLlmCall) (settings : DeclaredLlmSettings) : Prop :=
  ∀ e ∈ record.exchangesOf function.implementation.name, A_AtMost e.status 200 ∧ A_AtMost 200 e.status → OptionMatches e.seed settings.seed
/-- 乱数の条件（Lean、A4）：成功したどのレスポンスでも、Lean に渡された、推論サーバーが返した版は、宣言した版と一致する。 -/
abbrev serverVersionMatches (record : Record) (function : DeclaredLlmCall) (settings : DeclaredLlmSettings) : Prop :=
  ∀ e ∈ record.exchangesOf function.implementation.name, A_AtMost e.status 200 ∧ A_AtMost 200 e.status → OptionMatches e.serverVersion settings.serverVersion
end CallsLlm

/-! ### 定義 -/
/-- プロンプト prompts を、関数 function で、LLM（モデル modelName、設定値 settings）に送り、レスポンス responses を受け取る。 -/
abbrev C_CallsLlm (record : Record) (prompts : List ObservedValue) (function : DeclaredLlmCall) (modelName : String) (settings : DeclaredLlmSettings) (responses : List ObservedValue) : Prop :=
  CommitCondition record ∧ CallsLlm.observed record ∧ CallsLlm.recorded record ∧ CallsLlm.exchangesObserved record ∧ CallsLlm.exchangesRecorded record ∧ CallsLlm.connectionsOnlyRelay record function
  ∧ ArgumentsRead record function.implementation.name ∧ CallsLlm.modelsMatchReturned record function ∧ DigestMatches record ∧ CallsLlm.readByParser record ∧ CallsLlm.passedToLean record
  ∧ Specification.implemented record function.implementation
  ∧ CallsLlm.responseWritersMatch record function ∧ CallsLlm.responseWriteCountsMatch record function ∧ CallsLlm.responseWriteCountsWithinLimit record function
  ∧ CallsLlm.requestsMatch record function settings
  ∧ CallsLlm.promptReadersMatch record function ∧ CallsLlm.promptReadCountsMatch record function ∧ CallsLlm.promptReadCountsWithinLimit record function
  ∧ CallsInSeries record function.implementation.name ∧ CallsWithinSeriesLimit record function.implementation.name function.perSeriesLimit
  ∧ CallsLlm.requestPromptsMatch record prompts function ∧ CallsLlm.writtenResponsesMatchRelay record function ∧ CallsLlm.callsMap record prompts function responses
  ∧ FromEarlierInSeries record function.implementation.name prompts
  ∧ CallsLlm.modelMatches record function modelName ∧ CallsLlm.samplingMatches record function settings
  ∧ CallsLlm.serverStarted record function ∧ CallsLlm.sentToStartedServer record function
  ∧ CallsLlm.noAnswerInPrompts record function ∧ CallsLlm.requestCountMatches record function ∧ CallsLlm.requestCountWithinLimit record function
  ∧ CallsLlm.seedMatches record function settings ∧ CallsLlm.serverVersionMatches record function settings

/-! ## LLM の出力 -/

/-! ### 信頼性条件の定義 -/
namespace ExtractsOutputs
/-- artifact への記録条件（公理、A1）：実験のプロセスの取り出しの値（関数の名前、引数、読み書きした関数、読み書きしたファイル、呼び出しのプロセスと順番、プロセスの親子と起動・終了の順番）は、OS レベルで観測される。 -/
abbrev observed (record : Record) : Prop := A_Observed .osLevel (record.calls, record.processes, record.folderOperations)
/-- artifact への記録条件（公理、A2）：実験のプロセスの取り出しの値（関数の名前、引数、読み書きした関数、読み書きしたファイル、呼び出しのプロセスと順番、プロセスの親子と起動・終了の順番）は、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := A_RecordedIn record.artifact (record.calls, record.processes, record.folderOperations)
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop := A_Observed .parser (record.calls, record.processes, record.folderOperations)
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop := A_PassedToLogicVerifier .lean (record.calls, record.processes, record.folderOperations)
/-- コードの条件（Lean、A4）：Lean に渡された出力の書き込みの関数の並びは、宣言した関数の並びと一致する。 -/
abbrev outputWritersMatch (record : Record) (function : DeclaredExtract) : Prop := FolderUse.functionsMatch record "write" function.outputWrites
/-- コードの条件（Lean、A4）：（数を宣言した場合）どの関数でも、Lean に渡された出力の書き込みのファイルの数は、宣言した数と一致する。 -/
abbrev outputWriteCountsMatch (record : Record) (function : DeclaredExtract) : Prop := FolderUse.countsMatch record "write" function.outputWrites
/-- コードの条件（Lean、A4）：（上限を宣言した場合）どの関数でも、Lean に渡された出力の書き込みのファイルの数は、宣言した上限以下である。 -/
abbrev outputWriteCountsWithinLimit (record : Record) (function : DeclaredExtract) : Prop := FolderUse.countsWithinLimit record "write" function.outputWrites
/-- コードの条件（Lean、A4）：Lean に渡されたレスポンスの読み込みの関数の並びは、宣言した関数の並びと一致する。 -/
abbrev responseReadersMatch (record : Record) (function : DeclaredExtract) : Prop := FolderUse.functionsMatch record "read" function.responseReads
/-- コードの条件（Lean、A4）：（数を宣言した場合）どの関数でも、Lean に渡されたレスポンスの読み込みのファイルの数は、宣言した数と一致する。 -/
abbrev responseReadCountsMatch (record : Record) (function : DeclaredExtract) : Prop := FolderUse.countsMatch record "read" function.responseReads
/-- コードの条件（Lean、A4）：（上限を宣言した場合）どの関数でも、Lean に渡されたレスポンスの読み込みのファイルの数は、宣言した上限以下である。 -/
abbrev responseReadCountsWithinLimit (record : Record) (function : DeclaredExtract) : Prop :=
  FolderUse.countsWithinLimit record "read" function.responseReads
/-- 入力と出力の条件（Lean、A4）：どの i でも、出力 outputsᵢ は、レスポンス responsesᵢ を読んだ関数 function の呼び出しが書き込んだ出力のどれかと一致する。 -/
abbrev callsMap (record : Record) (responses : List ObservedValue) (function : DeclaredExtract) (outputs : List ObservedValue) : Prop :=
  ForEachIndex responses outputs fun a o => ∃ r ∈
    (record.callsWhere function.implementation.name fun c => (∃ i ∈ c.inputs, ObservedValueMatches a i)).flatMap (·.writes), ObservedValueMatches o r
/-- 入力と出力の条件（Lean、A4）：Lean に渡された、関数 function の取り出しの出力は、出力 outputs と一致する。 -/
abbrev outputsMatch (record : Record) (function : DeclaredExtract) (outputs : List ObservedValue) : Prop :=
  List.Forall₂ (List.Forall₂ ObservedValueMatches) ((record.extractionChecks.filter (fun k => decide (A_AtMost k.function function.implementation.name ∧ A_AtMost function.implementation.name k.function))).map (·.outputs)) [outputs]
/-- 入力と出力の条件（Lean、A4）：出力 outputs のどの値も、Lean に渡された、関数 function に渡されたものの文だけから成る出力（空の出力を含む）のどれかと一致する。 -/
abbrev fromInputs (record : Record) (function : DeclaredExtract) (outputs : List ObservedValue) : Prop :=
  ∀ k ∈ record.extractionChecks.filter (fun k => decide (A_AtMost k.function function.implementation.name ∧ A_AtMost function.implementation.name k.function)),
    ∀ u ∈ outputs, ∃ v ∈ outputs.filter (·.isEmpty) ++ k.fromInputs, ObservedValueMatches u v
/-- チェリーピックの条件（Lean、A4）：（数を宣言した場合）Lean に渡された取り出しの出力の数は、取り出せなかったものも含めて、宣言した数と一致する。 -/
abbrev outputCountMatches (function : DeclaredExtract) (outputs : List ObservedValue) : Prop := ∀ n ∈ function.outputCount.exactly?.toList, A_AtMost outputs.length n ∧ A_AtMost n outputs.length
/-- チェリーピックの条件（Lean、A4）：（上限を宣言した場合）Lean に渡された取り出しの出力の数は、取り出せなかったものも含めて、宣言した上限以下である。 -/
abbrev outputCountWithinLimit (function : DeclaredExtract) (outputs : List ObservedValue) : Prop := ∀ n ∈ function.outputCount.atMost?.toList, A_AtMost outputs.length n
end ExtractsOutputs

/-! ### 定義 -/
/-- LLM のレスポンス responses から、関数 function で、出力 outputs を取り出す。 -/
abbrev C_ExtractsOutputs (record : Record) (responses : List ObservedValue) (function : DeclaredExtract) (outputs : List ObservedValue) : Prop :=
  CommitCondition record ∧ ExtractsOutputs.observed record ∧ ExtractsOutputs.recorded record
  ∧ ArgumentsRead record function.implementation.name ∧ DigestMatches record ∧ ExtractsOutputs.readByParser record ∧ ExtractsOutputs.passedToLean record
  ∧ Specification.implemented record function.implementation
  ∧ ExtractsOutputs.outputWritersMatch record function ∧ ExtractsOutputs.outputWriteCountsMatch record function
  ∧ ExtractsOutputs.outputWriteCountsWithinLimit record function
  ∧ ExtractsOutputs.responseReadersMatch record function ∧ ExtractsOutputs.responseReadCountsMatch record function
  ∧ ExtractsOutputs.responseReadCountsWithinLimit record function
  ∧ CallsInSeries record function.implementation.name ∧ CallsWithinSeriesLimit record function.implementation.name function.perSeriesLimit
  ∧ ExtractsOutputs.callsMap record responses function outputs ∧ FromEarlierInSeries record function.implementation.name responses
  ∧ ExtractsOutputs.outputsMatch record function outputs ∧ ExtractsOutputs.fromInputs record function outputs
  ∧ ExtractsOutputs.outputCountMatches function outputs ∧ ExtractsOutputs.outputCountWithinLimit function outputs

/-! ## 出力の後処理 -/

/-! ### 信頼性条件の定義 -/
namespace Postprocesses
/-- artifact への記録条件（公理、A1）：実験のプロセスの後処理の値（関数の名前、引数、渡された出力、渡されたデータ、返した出力、渡されたシード、使われた乱数生成器の名前、呼び出しのプロセスと順番、プロセスの親子と起動・終了の順番）は、OS レベルで観測される。 -/
abbrev observed (record : Record) : Prop := A_Observed .osLevel (record.calls, record.processes)
/-- artifact への記録条件（公理、A2）：実験のプロセスの後処理の値（関数の名前、引数、渡された出力、渡されたデータ、返した出力、渡されたシード、使われた乱数生成器の名前、呼び出しのプロセスと順番、プロセスの親子と起動・終了の順番）は、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := A_RecordedIn record.artifact (record.calls, record.processes)
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop := A_Observed .parser (record.calls, record.processes)
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop := A_PassedToLogicVerifier .lean (record.calls, record.processes)
/-- コードの条件（Lean、A4）：（数を宣言した場合）Lean に渡された後処理の呼び出しの数は、宣言した数と一致する。 -/
abbrev callCountMatches (record : Record) (function : DeclaredPostprocess) : Prop :=
  CallCountMatches record function.implementation function.callCount
/-- コードの条件（Lean、A4）：（上限を宣言した場合）Lean に渡された後処理の呼び出しの数は、宣言した上限以下である。 -/
abbrev callCountWithinLimit (record : Record) (function : DeclaredPostprocess) : Prop :=
  CallCountWithinLimit record function.implementation function.callCount
/-- コードの条件（Lean、A4）：関数 function のどの呼び出しでも、宣言した引数のどれも、Lean に渡された引数のどれかと一致する。 -/
abbrev functionMatches (record : Record) (function : DeclaredPostprocess) : Prop := SettingsMatch record function.implementation
/-- 入力と出力の条件（Lean、A4）：どの i でも、出力 outputsᵢ は、出力 predictionsᵢ とデータ dataᵢ を受け取った関数 function の呼び出しの戻り値のどれかと一致する。 -/
abbrev callMaps (record : Record) (predictions data : List (List ObservedValue)) (function : DeclaredPostprocess) (outputs : List (List ObservedValue)) : Prop :=
  ForEachIndex₃ predictions data outputs fun y d o => ∃ r ∈
    (record.callsWhere function.implementation.name fun c => (∀ v ∈ y, (∃ i ∈ c.inputs, ObservedValueMatches v i)) ∧ ∀ v ∈ d, (∃ i ∈ c.inputs, ObservedValueMatches v i)).map (·.returned), List.Forall₂ ObservedValueMatches o r
/-- リーク防止の条件（Lean、A4）：関数 function のどの呼び出しでも、どれか 1 つの出力 predictionsᵢ とデータ dataᵢ で、Lean に渡された、渡されたもののどれも、predictionsᵢ と dataᵢ を合わせたもののどれかと一致する。 -/
abbrev onlyOutputs (record : Record) (predictions data : List (List ObservedValue)) (function : DeclaredPostprocess) : Prop :=
  ∀ c ∈ record.callsOf function.implementation.name, ∃ p ∈ predictions.zip data, ∀ u ∈ c.inputs, ∃ v ∈ p.1 ++ p.2, ObservedValueMatches u v
end Postprocesses

/-! ### 定義 -/
/-- 出力 predictions（推論の予測値や、LLM から取り出した出力）を、データ data を使い、関数 function で後処理し、出力 outputs を得る（データを使わない後処理では、dataᵢ は空）。 -/
abbrev C_Postprocesses (record : Record) (predictions data : List (List ObservedValue)) (function : DeclaredPostprocess) (outputs : List (List ObservedValue)) : Prop :=
  CommitCondition record ∧ Postprocesses.observed record ∧ Postprocesses.recorded record
  ∧ ArgumentsRead record function.implementation.name ∧ DigestMatches record ∧ Postprocesses.readByParser record ∧ Postprocesses.passedToLean record
  ∧ Specification.implemented record function.implementation
  ∧ Postprocesses.callCountMatches record function ∧ Postprocesses.callCountWithinLimit record function
  ∧ CallsInSeries record function.implementation.name ∧ CallsWithinSeriesLimit record function.implementation.name function.perSeriesLimit
  ∧ Postprocesses.functionMatches record function
  ∧ Postprocesses.callMaps record predictions data function outputs ∧ FromEarlierInSeries record function.implementation.name (predictions ++ data).flatten
  ∧ Postprocesses.onlyOutputs record predictions data function
  ∧ SeedMatches record function.implementation.name function.seed ∧ GeneratorMatches record function.implementation.name function.generator

/-! ## 評価指標の計算 -/

/-! ### 信頼性条件の定義 -/
namespace ComputesMetric
/-- artifact への記録条件（公理、A1）：実験のプロセスの評価指標の値（関数の名前、引数（設定値）、渡された予測値、渡された目的変数、返した値、読み書きした関数、読み書きしたファイル）は、OS レベルで観測される。 -/
abbrev observed (record : Record) : Prop := A_Observed .osLevel (record.calls, record.fileWriters)
/-- artifact への記録条件（公理、A2）：実験のプロセスの評価指標の値（関数の名前、引数（設定値）、渡された予測値、渡された目的変数、返した値、読み書きした関数、読み書きしたファイル）は、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := A_RecordedIn record.artifact (record.calls, record.fileWriters)
/-- artifact への記録条件（GitHub、A4）：artifact の宣言した出力の名前の値の並びは、評価指標の関数が返した値 metricValues の並びと一致する。 -/
abbrev valuesOutput (record : Record) (function : DeclaredEvaluate) (metricValues : List ObservedValue) : Prop :=
  A_AtMost (valuesAt record.outputs function.output) [metricValues.filterMap (·.number)] ∧ A_AtMost [metricValues.filterMap (·.number)] (valuesAt record.outputs function.output)
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop :=
  A_Observed .parser (record.calls, record.fileWriters, record.outputs, record.outputFlags)
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop :=
  A_PassedToLogicVerifier .lean (record.calls, record.fileWriters, record.outputs, record.outputFlags)
/-- コードの条件（Lean、A4）：関数 function のどの呼び出しでも、宣言した引数（設定値）のどれも、Lean に渡された引数（設定値）のどれかと一致する。 -/
abbrev functionMatches (record : Record) (function : DeclaredEvaluate) : Prop := SettingsMatch record function.implementation
/-- チェリーピックの条件（Lean、A4）：（数を宣言した場合）Lean に渡された評価指標の関数の呼び出しの数は、宣言した数と一致する。 -/
abbrev callCountMatches (record : Record) (function : DeclaredEvaluate) : Prop :=
  CallCountMatches record function.implementation function.callCount
/-- チェリーピックの条件（Lean、A4）：（上限を宣言した場合）Lean に渡された評価指標の関数の呼び出しの数は、宣言した上限以下である。 -/
abbrev callCountWithinLimit (record : Record) (function : DeclaredEvaluate) : Prop :=
  CallCountWithinLimit record function.implementation function.callCount
/-- 入力と出力の条件（Lean、A4）：どの i でも、値 metricValuesᵢ は、予測値 predictionsᵢ と正解 labelsᵢ を受け取った関数 function の呼び出しの戻り値のどれかと一致する。 -/
abbrev callsMap (record : Record) (predictions labels : List ObservedValue) (function : DeclaredEvaluate) (metricValues : List ObservedValue) : Prop :=
  ForEachIndex₃ predictions labels metricValues fun y a v => ∃ r ∈
    (record.callsWhere function.implementation.name fun c => (∃ i ∈ c.inputs, ObservedValueMatches y i) ∧ (∃ i ∈ c.inputs, ObservedValueMatches a i)).flatMap (·.returned), ObservedValueMatches v r
/-- 入力と出力の条件（Lean、A4）：どの i でも、正解 labelsᵢ は、予測値 predictionsᵢ を受け取った関数 function の呼び出しの入力のどれかと一致する。 -/
abbrev rowsAligned (record : Record) (predictions labels : List ObservedValue) (function : DeclaredEvaluate) : Prop :=
  ForEachIndex predictions labels fun y a => ∃ r ∈
    (record.callsWhere function.implementation.name fun c => (∃ i ∈ c.inputs, ObservedValueMatches y i)).flatMap (·.inputs), ObservedValueMatches a r
/-- チェリーピックの条件（Lean、A4）：Lean に渡された、artifact の評価指標を計算できたかどうかの並びの長さは、値 metricValues の数と一致する。 -/
abbrev flagCountMatches (record : Record) (function : DeclaredEvaluate) (metricValues : List ObservedValue) : Prop :=
  A_AtMost ((valuesAt record.outputFlags function.flagOutput).map List.length) [metricValues.length] ∧ A_AtMost [metricValues.length] ((valuesAt record.outputFlags function.flagOutput).map List.length)
/-- チェリーピックの条件（Lean、A4）：どの i でも、artifact の評価指標を計算できたかどうかの並びの i 番目が false なら、値 metricValuesᵢ の数の値は、宣言した値と一致する。 -/
abbrev failedValueMatches (record : Record) (function : DeclaredEvaluate) (metricValues : List ObservedValue) : Prop :=
  ∀ flags ∈ valuesAt record.outputFlags function.flagOutput, ∀ p ∈ metricValues.zip flags, A_AtMost p.2 false ∧ A_AtMost false p.2 → OptionMatches p.1.number (some function.failedValue)
/-- チェリーピックの条件（Lean、A4）：予測値 predictions のうち、空のものの数は、Lean に渡された、評価指標を計算できなかった出力の数以下である。 -/
abbrev emptyPredictionsFailed (record : Record) (predictions : List ObservedValue) (function : DeclaredEvaluate) : Prop :=
  ∀ flags ∈ valuesAt record.outputFlags function.flagOutput, A_AtMost (predictions.countP ObservedValue.isEmpty) (flags.countP fun b => decide (A_AtMost b false ∧ A_AtMost false b))
/-- artifact への記録条件（Lean、A4）：Lean に渡された実験の出力の書き込みの関数は、宣言した関数と一致する。 -/
abbrev outputWritersMatch (record : Record) (function : DeclaredEvaluate) : Prop :=
  A_AtMost (valuesAt record.fileWriters function.outputFile) [function.outputWriters] ∧ A_AtMost [function.outputWriters] (valuesAt record.fileWriters function.outputFile)
end ComputesMetric

/-! ### 定義 -/
/-- 予測値 predictions と正解 labels から、関数 function で評価指標を計算し、値 metricValues を得る。 -/
abbrev C_ComputesMetric (record : Record) (predictions labels : List ObservedValue) (function : DeclaredEvaluate) (metricValues : List ObservedValue) : Prop :=
  CommitCondition record ∧ ComputesMetric.observed record ∧ ComputesMetric.recorded record ∧ ComputesMetric.valuesOutput record function metricValues
  ∧ ArgumentsRead record function.implementation.name ∧ DigestMatches record ∧ ComputesMetric.readByParser record ∧ ComputesMetric.passedToLean record
  ∧ Specification.implemented record function.implementation
  ∧ ComputesMetric.functionMatches record function ∧ ComputesMetric.callCountMatches record function ∧ ComputesMetric.callCountWithinLimit record function
  ∧ ComputesMetric.callsMap record predictions labels function metricValues ∧ ComputesMetric.rowsAligned record predictions labels function
  ∧ ComputesMetric.flagCountMatches record function metricValues ∧ ComputesMetric.failedValueMatches record function metricValues
  ∧ ComputesMetric.emptyPredictionsFailed record predictions function ∧ ComputesMetric.outputWritersMatch record function

/-! ## 集計 -/

/-! ### 信頼性条件の定義 -/
namespace Aggregates
/-- artifact への記録条件（公理、A1）：実験のプロセスの集計の値（関数の名前、引数（設定値）、渡された値、返した値、読み書きした関数、読み書きしたファイル）は、OS レベルで観測される。 -/
abbrev observed (record : Record) : Prop := A_Observed .osLevel (record.calls, record.fileWriters)
/-- artifact への記録条件（公理、A2）：実験のプロセスの集計の値（関数の名前、引数（設定値）、渡された値、返した値、読み書きした関数、読み書きしたファイル）は、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := A_RecordedIn record.artifact (record.calls, record.fileWriters)
/-- artifact への記録条件（GitHub、A4）：artifact の宣言した出力の名前の値の並びは、集計の関数が返した値 aggregated の並びと一致する。 -/
abbrev valueOutput (record : Record) (function : DeclaredAggregate) (aggregated : List ObservedValue) : Prop :=
  A_AtMost (valuesAt record.outputs function.output) [aggregated.filterMap (·.number)] ∧ A_AtMost [aggregated.filterMap (·.number)] (valuesAt record.outputs function.output)
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop := A_Observed .parser (record.calls, record.fileWriters, record.outputs)
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop := A_PassedToLogicVerifier .lean (record.calls, record.fileWriters, record.outputs)
/-- コードの条件（Lean、A4）：関数 function のどの呼び出しでも、宣言した引数（設定値）のどれも、Lean に渡された引数（設定値）のどれかと一致する。 -/
abbrev functionMatches (record : Record) (function : DeclaredAggregate) : Prop := SettingsMatch record function.implementation
/-- コードの条件（Lean、A4）：どの i でも、Lean に渡された入力の値 metricValuesᵢ と集計の出力の値 aggregatedᵢ が数かどうかは、どちらも true と一致する。 -/
abbrev valuesAreNumbers (metricValues : List (List ObservedValue)) (aggregated : List ObservedValue) : Prop :=
  ForEachIndex metricValues aggregated fun vs g => A_AtMost (vs.all (·.number.isSome)) true ∧ A_AtMost true (vs.all (·.number.isSome)) ∧ A_AtMost g.number.isSome true ∧ A_AtMost true g.number.isSome
/-- コードの条件（Lean、A4）：どの i でも、Lean に渡された集計の出力の値 aggregatedᵢ と、入力の値 metricValuesᵢ から宣言した方法で計算した値との差は、宣言した幅以下である。 -/
abbrev computedAsDeclared (metricValues : List (List ObservedValue)) (function : DeclaredAggregate) (aggregated : List ObservedValue) : Prop :=
  ForEachIndex metricValues aggregated fun vs g => ∀ x ∈ g.number.toList, A_AtMost |x - function.compute (vs.filterMap (·.number))| function.tolerance
/-- 入力と出力の条件（Lean、A4）：どの i でも、集計値 aggregatedᵢ は、値の集まり metricValuesᵢ を受け取った関数 function の呼び出しの戻り値のどれかと一致する。 -/
abbrev callMaps (record : Record) (metricValues : List (List ObservedValue)) (function : DeclaredAggregate) (aggregated : List ObservedValue) : Prop :=
  ForEachIndex metricValues aggregated fun vs g => ∃ r ∈
    (record.callsWhere function.implementation.name fun c => ∀ v ∈ vs, (∃ i ∈ c.inputs, ObservedValueMatches v i)).flatMap (·.returned), ObservedValueMatches g r
/-- チェリーピックの条件（Lean、A4）：（数を宣言した場合）Lean に渡された集計の関数の呼び出しの数は、宣言した数と一致する。 -/
abbrev callCountMatches (record : Record) (function : DeclaredAggregate) : Prop :=
  CallCountMatches record function.implementation function.callCount
/-- チェリーピックの条件（Lean、A4）：（上限を宣言した場合）Lean に渡された集計の関数の呼び出しの数は、宣言した上限以下である。 -/
abbrev callCountWithinLimit (record : Record) (function : DeclaredAggregate) : Prop :=
  CallCountWithinLimit record function.implementation function.callCount
/-- チェリーピックの条件（Lean、A4）：Lean に渡された本番の run の数は、失敗した run も含めて、宣言した数と一致する。 -/
abbrev runCountMatches (record : Record) (function : DeclaredAggregate) : Prop := A_AtMost record.experimentRunCount function.runCount ∧ A_AtMost function.runCount record.experimentRunCount
/-- artifact への記録条件（Lean、A4）：Lean に渡された実験の出力の書き込みの関数は、宣言した関数と一致する。 -/
abbrev outputWritersMatch (record : Record) (function : DeclaredAggregate) : Prop :=
  A_AtMost (valuesAt record.fileWriters function.outputFile) [function.outputWriters] ∧ A_AtMost [function.outputWriters] (valuesAt record.fileWriters function.outputFile)
end Aggregates

/-! ### 定義 -/
/-- 評価指標の値の集まり metricValues を、関数 function で集計し、集計値 aggregated を得る。 -/
abbrev C_Aggregates (record : Record) (metricValues : List (List ObservedValue)) (function : DeclaredAggregate) (aggregated : List ObservedValue) : Prop :=
  CommitCondition record ∧ Aggregates.observed record ∧ Aggregates.recorded record ∧ Aggregates.valueOutput record function aggregated
  ∧ ArgumentsRead record function.implementation.name ∧ DigestMatches record ∧ Aggregates.readByParser record ∧ Aggregates.passedToLean record
  ∧ Specification.implemented record function.implementation
  ∧ Aggregates.functionMatches record function ∧ Aggregates.valuesAreNumbers metricValues aggregated ∧ Aggregates.computedAsDeclared metricValues function aggregated
  ∧ Aggregates.callMaps record metricValues function aggregated
  ∧ Aggregates.callCountMatches record function ∧ Aggregates.callCountWithinLimit record function ∧ Aggregates.runCountMatches record function ∧ Aggregates.outputWritersMatch record function

/-! ## 統計的評価 -/

/-! ### 信頼性条件の定義 -/
namespace EvaluatesStatistically
/-- artifact への記録条件（公理、A1）：実験のプロセスの統計的評価の値（関数の名前、引数（設定値）、渡された値、返した値）は、OS レベルで観測される。 -/
abbrev observed (record : Record) : Prop := A_Observed .osLevel record.calls
/-- artifact への記録条件（公理、A2）：実験のプロセスの統計的評価の値（関数の名前、引数（設定値）、渡された値、返した値）は、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := A_RecordedIn record.artifact record.calls
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop := A_Observed .parser record.calls
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop := A_PassedToLogicVerifier .lean record.calls
/-- コードの条件（Lean、A4）：関数 function のどの呼び出しでも、宣言した引数（設定値）のどれも、Lean に渡された引数（設定値）のどれかと一致する。 -/
abbrev functionMatches (record : Record) (function : DeclaredStatisticalEvaluation) : Prop := SettingsMatch record function.implementation
/-- 入力と出力の条件（Lean、A4）：どの i でも、結果 resultᵢ は、値の集まり metricValuesᵢ を受け取った関数 function の呼び出しの戻り値のどれかと一致する。 -/
abbrev callMaps (record : Record) (metricValues : List (List ObservedValue)) (function : DeclaredStatisticalEvaluation) (result : List ObservedValue) : Prop :=
  ForEachIndex metricValues result fun vs b => ∃ r ∈
    (record.callsWhere function.implementation.name fun c => ∀ v ∈ vs, (∃ i ∈ c.inputs, ObservedValueMatches v i)).flatMap (·.returned), ObservedValueMatches b r
/-- チェリーピックの条件（Lean、A4）：（数を宣言した場合）Lean に渡された統計的評価の関数の呼び出しの数は、宣言した数と一致する。 -/
abbrev callCountMatches (record : Record) (function : DeclaredStatisticalEvaluation) : Prop :=
  CallCountMatches record function.implementation function.callCount
/-- チェリーピックの条件（Lean、A4）：（上限を宣言した場合）Lean に渡された統計的評価の関数の呼び出しの数は、宣言した上限以下である。 -/
abbrev callCountWithinLimit (record : Record) (function : DeclaredStatisticalEvaluation) : Prop :=
  CallCountWithinLimit record function.implementation function.callCount
/-- チェリーピックの条件（selective inference 検証器、A4）：（複数の候補から選んだ後に検定する場合）Lean に渡された、selective inference 検証器の「選択を条件付けて補正している」の判定は、true と一致する。 -/
abbrev selectionCorrected (record : Record) (function : DeclaredStatisticalEvaluation) : Prop :=
  A_AtMost function.candidateCount.isSome true ∧ A_AtMost true function.candidateCount.isSome → A_AtMost ((record.selectiveChecks.filter (fun k => decide (A_AtMost k.function function.implementation.name ∧ A_AtMost function.implementation.name k.function))).map (·.corrected)) [true] ∧ A_AtMost [true] ((record.selectiveChecks.filter (fun k => decide (A_AtMost k.function function.implementation.name ∧ A_AtMost function.implementation.name k.function))).map (·.corrected))
end EvaluatesStatistically

/-! ### 定義 -/
/-- 評価指標の値の集まり metricValues を、関数 function で統計的に評価し、結果 result を得る。 -/
abbrev C_EvaluatesStatistically (record : Record) (metricValues : List (List ObservedValue)) (function : DeclaredStatisticalEvaluation) (result : List ObservedValue) : Prop :=
  CommitCondition record ∧ EvaluatesStatistically.observed record ∧ EvaluatesStatistically.recorded record
  ∧ ArgumentsRead record function.implementation.name ∧ DigestMatches record ∧ EvaluatesStatistically.readByParser record ∧ EvaluatesStatistically.passedToLean record
  ∧ Specification.implemented record function.implementation
  ∧ EvaluatesStatistically.functionMatches record function ∧ EvaluatesStatistically.callMaps record metricValues function result
  ∧ EvaluatesStatistically.callCountMatches record function ∧ EvaluatesStatistically.callCountWithinLimit record function ∧ EvaluatesStatistically.selectionCorrected record function

/-! ## 文献の取得 -/

/-! ### 信頼性条件の定義 -/
namespace RetrievesLiterature
/-- artifact への記録条件（公理、A1）：検索の MCP ツールが受けた値と返した値（MCP ツールの名前、検索の語、返した文献）は、agent の実行環境の hook で観測される。 -/
abbrev searchObserved (record : Record) : Prop := A_Observed .agentHook record.agentLog.searchResults
/-- artifact への記録条件（公理、A2）：検索の MCP ツールが受けた値と返した値（MCP ツールの名前、検索の語、返した文献）は、GitHub の agent のログに記録される。 -/
abbrev searchRecorded (record : Record) : Prop := A_RecordedIn record.agentLog record.agentLog.searchResults
/-- artifact への記録条件（公理、A1）：実験の前に取得した文献のファイルの値（識別子と版、ファイルのチェックサム）は、プロセスの外で観測される。 -/
abbrev observed (record : Record) : Prop := A_Observed .outsideProcess record.literatureDownloads
/-- artifact への記録条件（公理、A2）：実験の前に取得した文献のファイルの値（識別子と版、ファイルのチェックサム）は、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := A_RecordedIn record.artifact record.literatureDownloads
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop := A_Observed .parser record.literatureDownloads
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop := A_PassedToLogicVerifier .lean record.literatureDownloads
/-- 宣言一致の条件（Lean、A4）：宣言した識別子と版は、Lean に渡された識別子と版のどれかと一致する。 -/
abbrev sourceMatches (record : Record) (literature : DeclaredLiterature) : Prop :=
  ∃ r ∈ record.literatureDownloads.map (·.source), A_AtMost literature.source r ∧ A_AtMost r literature.source
/-- 宣言一致の条件（Lean、A4）：宣言した文献のどのダウンロードでも、Lean に渡された文献のファイルのチェックサムは、宣言したチェックサムと一致する。 -/
abbrev checksumMatches (record : Record) (literature : DeclaredLiterature) : Prop :=
  ∀ d ∈ record.literatureDownloads, A_AtMost d.source literature.source ∧ A_AtMost literature.source d.source → A_AtMost d.checksum literature.checksum ∧ A_AtMost literature.checksum d.checksum
/-- チェリーピックの条件（Agentのログを検証する（ログの改変の検知）、一致）：Lean に渡された、ログの改変の検知の数は、どれも 0 と一致する。 -/
abbrev logIntact (record : Record) : Prop := AgentLogIntact record
/-- チェリーピックの条件（Agentのログを検証する（検索の結果との照合）、一致）：（利用者が文献を渡していない場合）宣言した、使う文献は、Lean に渡された、agent のログにある検索の MCP ツールの結果のどれかと一致する。 -/
abbrev inSearchResults (record : Record) (literature : DeclaredLiterature) : Prop :=
  A_AtMost literature.givenByUser false ∧ A_AtMost false literature.givenByUser → ∃ r ∈ record.agentLog.searchResults, A_AtMost literature.source r ∧ A_AtMost r literature.source
/-- チェリーピックの条件（Agentのログを検証する（ブラックリストとの照合、ログの改変の検知）、一致）：Lean に渡された、agent が検索の MCP ツールを通さずに文献を取得した回数は、0 と一致する。 -/
abbrev noRetrievalOutsideSearch (record : Record) : Prop := A_AtMost record.agentLog.retrievalsOutsideSearch 0 ∧ A_AtMost 0 record.agentLog.retrievalsOutsideSearch
/-- チェリーピックの条件（Agentのログを検証する（利用者の発言との照合）、一致）：（利用者が文献を渡した場合）宣言した、使う文献（識別子と版）は、Lean に渡された、agent のログにある利用者の発言の URL のどれかと一致する。 -/
abbrev userGiven (record : Record) (literature : DeclaredLiterature) : Prop :=
  A_AtMost literature.givenByUser true ∧ A_AtMost true literature.givenByUser → ∃ r ∈ record.agentLog.userUrls, A_AtMost literature.source r ∧ A_AtMost r literature.source
end RetrievesLiterature

/-! ### 定義 -/
/-- AIRAS の検索の MCP ツールから、文献 literature を取得する。 -/
abbrev C_RetrievesLiterature (record : Record) (literature : DeclaredLiterature) : Prop :=
  CommitCondition record ∧ RetrievesLiterature.searchObserved record ∧ RetrievesLiterature.searchRecorded record ∧ RetrievesLiterature.observed record ∧ RetrievesLiterature.recorded record
  ∧ DigestMatches record ∧ RetrievesLiterature.readByParser record ∧ RetrievesLiterature.passedToLean record
  ∧ RetrievesLiterature.sourceMatches record literature ∧ RetrievesLiterature.checksumMatches record literature
  ∧ RetrievesLiterature.logIntact record ∧ RetrievesLiterature.inSearchResults record literature
  ∧ RetrievesLiterature.noRetrievalOutsideSearch record ∧ RetrievesLiterature.userGiven record literature

/-! ## 文献の参照 -/

/-! ### 信頼性条件の定義 -/
namespace RefersToEntry
/-- 文献の条件（Lean、A4）：宣言した場所について Lean に渡された記載（表の欄、引用した文）は、宣言した記載と一致する。 -/
abbrev contentMatches (record : Record) (literature : DeclaredLiterature) (entry : DeclaredEntry) : Prop :=
  A_AtMost ((record.literatureEntriesOf literature.source entry.location).map (·.content)) [entry.content] ∧ A_AtMost [entry.content] ((record.literatureEntriesOf literature.source entry.location).map (·.content))
/-- 文献の条件（Lean、A4）：（表の場合）Lean に渡された表の行と列の見出しは、宣言した意味（対象、指標、条件）と一致する。 -/
abbrev headersMatch (record : Record) (literature : DeclaredLiterature) (entry : DeclaredEntry) : Prop :=
  entry.kind = EntryKind.table → A_AtMost ((record.literatureEntriesOf literature.source entry.location).map (·.headers)) [entry.meaning] ∧ A_AtMost [entry.meaning] ((record.literatureEntriesOf literature.source entry.location).map (·.headers))
/-- 文献の条件（LLM as a judge、A4）：（本文の文の場合）Lean に渡された、LLM as a judge の「引用した文は、宣言した意味を支えている」の判定は、pass と一致する。 -/
abbrev sentenceSupportsMeaning (record : Record) (entry : DeclaredEntry) : Prop :=
  entry.kind = EntryKind.sentence → A_AtMost ((record.literatureJudgementsOf entry.location "meaning").map (·.verdict)) ["pass"] ∧ A_AtMost ["pass"] ((record.literatureJudgementsOf entry.location "meaning").map (·.verdict))
/-- 文献の条件（なし（図を読む検証器が無い））：（図の場合）図から読んだ値は、宣言した記載と一致する。 -/
abbrev figureRead (entry : DeclaredEntry) : Prop := entry.kind = EntryKind.figure → FigureValueRead entry.location entry.content
end RefersToEntry

/-! ### 定義 -/
/-- 文献 literature の記載 entry を参照する。 -/
abbrev C_RefersToEntry (record : Record) (literature : DeclaredLiterature) (entry : DeclaredEntry) : Prop :=
  CommitCondition record ∧ RefersToEntry.contentMatches record literature entry ∧ RefersToEntry.headersMatch record literature entry
  ∧ RefersToEntry.sentenceSupportsMeaning record entry ∧ RefersToEntry.figureRead entry

/-! ## 文献の利用 -/

/-! ### 信頼性条件の定義 -/
namespace UsesEntry
/-- 文献の条件（Lean、A4）：（比べる数の場合）Lean に渡された、この研究のデータ、評価器、指標のうち、文献がその数を出したときのものと違う項目の集まりは、空の集まりと一致する。 -/
abbrev comparisonBasisMatches (record : Record) (entry : DeclaredEntry) (purpose : DeclaredUse) : Prop :=
  purpose.purpose = Purpose.comparison → A_AtMost ((record.literatureComparisonsOf entry.location "comparison").map (·.differingItems)) [[]] ∧ A_AtMost [[]] ((record.literatureComparisonsOf entry.location "comparison").map (·.differingItems))
/-- 文献の条件（Lean、A4）：（データセット、コードの出典の場合）Lean に渡された、取得元とチェックサム（commit）のうち、文献が示すものと違う項目の集まりは、空の集まりと一致する。 -/
abbrev sourceMatches (record : Record) (entry : DeclaredEntry) (purpose : DeclaredUse) : Prop :=
  purpose.purpose = Purpose.source → A_AtMost ((record.literatureComparisonsOf entry.location "source").map (·.differingItems)) [[]] ∧ A_AtMost [[]] ((record.literatureComparisonsOf entry.location "source").map (·.differingItems))
/-- 文献の条件（Lean、A4）：（設定値の出典の場合）宣言した設定値は、文献が示す値と一致する。 -/
abbrev settingMatches (entry : DeclaredEntry) (purpose : DeclaredUse) : Prop := purpose.purpose = Purpose.setting → A_AtMost purpose.value entry.content ∧ A_AtMost entry.content purpose.value
/-- 文献の条件（LLM as a judge、A4）：（主張の根拠の場合）Lean に渡された、LLM as a judge の「引用した文は、論文の主張を支えている」の判定は、pass と一致する。 -/
abbrev claimSupported (record : Record) (entry : DeclaredEntry) (purpose : DeclaredUse) : Prop :=
  purpose.purpose = Purpose.claim → A_AtMost ((record.literatureJudgementsOf entry.location "claim").map (·.verdict)) ["pass"] ∧ A_AtMost ["pass"] ((record.literatureJudgementsOf entry.location "claim").map (·.verdict))
/-- 文献の条件（Lean、A4）：（引用する研究との違いを言う場合）Lean に渡された宣言の比較のどれかで、この研究の宣言と引用する研究の宣言で違う項目のどれも、宣言した違いの項目のどれかと一致する。 -/
abbrev declarationsDifferOnly (record : Record) (entry : DeclaredEntry) (purpose : DeclaredUse) : Prop :=
  purpose.purpose = Purpose.difference → ∃ k ∈ record.literatureComparisonsOf entry.location "declaration",
    ∀ u ∈ k.differingItems, ∃ v ∈ purpose.differences, A_AtMost u v ∧ A_AtMost v u
/-- 文献の条件（Lean、A4）：（引用する研究との違いを言う場合）Lean に渡された実験コードの比較のどれかで、この研究の実験コードと引用する研究の実験コードで違う項目のどれも、宣言した違いの項目のどれかと一致する。 -/
abbrev codeDiffersOnly (record : Record) (entry : DeclaredEntry) (purpose : DeclaredUse) : Prop :=
  purpose.purpose = Purpose.difference → ∃ k ∈ record.literatureComparisonsOf entry.location "code",
    ∀ u ∈ k.differingItems, ∃ v ∈ purpose.differences, A_AtMost u v ∧ A_AtMost v u
/-- 文献の条件（Lean、A4）：（仕様の出どころの場合）仕様 S が指す場所は、宣言した文献の記載の場所と一致する。 -/
abbrev specificationMatches (entry : DeclaredEntry) (purpose : DeclaredUse) : Prop :=
  purpose.purpose = Purpose.specification → A_AtMost purpose.value entry.location ∧ A_AtMost entry.location purpose.value
end UsesEntry

/-! ### 定義 -/
/-- 参照した記載 entry を、用途 purpose に使う。 -/
abbrev C_UsesEntry (record : Record) (entry : DeclaredEntry) (purpose : DeclaredUse) : Prop :=
  CommitCondition record ∧ UsesEntry.comparisonBasisMatches record entry purpose ∧ UsesEntry.sourceMatches record entry purpose
  ∧ UsesEntry.settingMatches entry purpose ∧ UsesEntry.claimSupported record entry purpose
  ∧ UsesEntry.declarationsDifferOnly record entry purpose ∧ UsesEntry.codeDiffersOnly record entry purpose
  ∧ UsesEntry.specificationMatches entry purpose

/-! ## 論文の作成 -/

/-! ### 信頼性条件の定義 -/
namespace WritesPaper
/-- artifact への記録条件（GitHub、A4）：Lean に渡された、論文のファイル、判定の結果を最後に変えた commit、ビルドに使った論文のファイルがビルドの commit のものと同じかどうかは、それぞれ宣言した論文のファイル、判定の結果を置いた commit、true と一致する。 -/
abbrev builtFromJudgedCommit (record : Record) (judgement : JudgedTargetClaims) (paper : DeclaredPaper) : Prop :=
  A_AtMost record.paperCheck.source paper.source ∧ A_AtMost paper.source record.paperCheck.source ∧ A_AtMost record.paperCheck.judgedCommit judgement.commit ∧ A_AtMost judgement.commit record.paperCheck.judgedCommit ∧
    A_AtMost record.paperCheck.sourceMatchesBuildCommit true ∧ A_AtMost true record.paperCheck.sourceMatchesBuildCommit
/-- 工程間の一致の条件（Lean、A4）：Lean に渡された論文の文の数は、1 以上である。 -/
abbrev hasSentences (record : Record) : Prop := A_AtMost 1 record.paperCheck.sentences.length
/-- 工程間の一致の条件（Lean、A4）：Lean に渡された、ツリーの節（T か C）を指さない論文の文の集まりは、空の集まりと一致する。 -/
abbrev sentencesPointToNodes (record : Record) : Prop := A_AtMost record.paperCheck.unpointedSentences [] ∧ A_AtMost [] record.paperCheck.unpointedSentences
/-- 工程間の一致の条件（Lean、A4）：Lean に渡された、論文に埋め込まれた値のチェックサムは、判定の値のファイルの値のチェックサムと一致する。 -/
abbrev embeddedValuesMatch (record : Record) : Prop :=
  List.Forall₂ (fun a b => A_AtMost a b ∧ A_AtMost b a) record.paperCheck.embeddedValueChecksums record.paperCheck.judgedValueChecksums
/-- 工程間の一致の条件（Lean、A4）：Lean に渡された、論文の宣言の値のうち、文が指す節の下の C が使う宣言のものでない値の集まりは、空の集まりと一致する。 -/
abbrev declaredValuesBound (record : Record) : Prop := A_AtMost record.paperCheck.unboundDeclaredValues.length 0 ∧ A_AtMost 0 record.paperCheck.unboundDeclaredValues.length
/-- 工程間の一致の条件（Lean、A4）：Lean に渡された、本文に埋め込み以外で書かれた数の集まりは、空の集まりと一致する。 -/
abbrev noWrittenNumbers (record : Record) : Prop := A_AtMost record.paperCheck.writtenNumbers [] ∧ A_AtMost [] record.paperCheck.writtenNumbers
/-- 工程間の一致の条件（LLM as a judge、A4）：論文のどの文でも、Lean に渡された、LLM as a judge の「文が指す節の意味のとおりに書かれている」の判定は、pass と一致する。 -/
abbrev judgedPass (record : Record) : Prop :=
  ∀ s ∈ record.paperCheck.sentences, A_AtMost ((record.paperJudgements.filter (fun j => decide (A_AtMost j.sentence s.1 ∧ A_AtMost s.1 j.sentence))).map (·.verdict)) ["pass"] ∧ A_AtMost ["pass"] ((record.paperJudgements.filter (fun j => decide (A_AtMost j.sentence s.1 ∧ A_AtMost s.1 j.sentence))).map (·.verdict))
/-- チェリーピックの条件（Lean、A4）：宣言したメインの主張は、Lean に渡された、論文の文が指す節のどれかと一致する。 -/
abbrev mainClaimStated (record : Record) (paper : DeclaredPaper) : Prop :=
  ∃ r ∈ record.paperCheck.sentences.map (·.2), A_AtMost paper.mainClaim r ∧ A_AtMost r paper.mainClaim
/-- チェリーピックの条件（Lean、A4）：偽の節を指すどの文も、Lean に渡された、否定の形で書かれた文のどれかと一致する。 -/
abbrev falseNodesNegated (record : Record) : Prop :=
  ∀ s ∈ record.paperCheck.sentences, (∃ n ∈ record.paperCheck.falseNodes, A_AtMost s.2 n ∧ A_AtMost n s.2) →
    ∃ r ∈ record.paperCheck.negatedSentences, A_AtMost s.1 r ∧ A_AtMost r s.1
/-- チェリーピックの条件（GitHub、A4）：Lean に渡された、main の書き換え（force push と削除）の回数は、0 と一致する。 -/
abbrev mainNotRewritten (record : Record) : Prop := A_AtMost record.paperCheck.mainRewriteCount 0 ∧ A_AtMost 0 record.paperCheck.mainRewriteCount
end WritesPaper

/-! ### 定義 -/
/-- 判定の結果 judgement（ターゲット主張の Lean の式、値、判定）から、論文 paper を作る。 -/
abbrev C_WritesPaper (record : Record) (judgement : JudgedTargetClaims) (paper : DeclaredPaper) : Prop :=
  CommitCondition record ∧ WritesPaper.builtFromJudgedCommit record judgement paper
  ∧ WritesPaper.hasSentences record ∧ WritesPaper.sentencesPointToNodes record
  ∧ WritesPaper.embeddedValuesMatch record ∧ WritesPaper.declaredValuesBound record ∧ WritesPaper.noWrittenNumbers record
  ∧ WritesPaper.judgedPass record
  ∧ WritesPaper.mainClaimStated record paper ∧ WritesPaper.falseNodesNegated record ∧ WritesPaper.mainNotRewritten record


end MlReliabilityConditions
