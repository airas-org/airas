import Mathlib
import Lean.Data.Json
import Lean.Elab.Deriving.FromToJson

namespace MlReliabilityConditions

/-- 記録のファイル（values.json）の有理数。Python の Fraction の文字列（"分子/分母" か "整数"）か、JSON の整数。 -/
instance : Lean.FromJson ℚ where
  fromJson?
    | .str s =>
      match s.splitOn "/" with
      | [n] =>
        match n.toInt? with
        | some n => pure (n : ℚ)
        | none => throw s!"有理数ではない: {s}"
      | [n, d] =>
        match n.toInt?, d.toNat? with
        | some n, some (d + 1) => pure ((n : ℚ) / ((d + 1 : ℕ) : ℚ))
        | _, _ => throw s!"有理数ではない: {s}"
      | _ => throw s!"有理数ではない: {s}"
    | .num ⟨n, 0⟩ => pure (n : ℚ)
    | j => throw s!"有理数ではない: {j.compress}"

/-! ## 共通の型 -/

/-- 有理数を、中核が計算できる項（mkRat 分子 分母）にする。 -/
instance : Lean.ToExpr ℚ where
  toExpr q := Lean.mkApp2 (Lean.mkConst ``mkRat) (Lean.toExpr q.num) (Lean.toExpr q.den)
  toTypeExpr := Lean.mkConst ``Rat

/-- 1 行。行の SHA-256 を数にしたものと、元の並びでの位置。 -/
structure Row where
  hash : ℕ
  position : ℕ
  deriving DecidableEq, Inhabited, Lean.FromJson, Lean.ToExpr

/-- 1 回の実行の artifact。GitHub が記録した digest で指す。中身は Lean の外にある。 -/
structure Artifact where
  /-- GitHub が記録した digest -/
  digest : String
  deriving DecidableEq, Inhabited, Lean.FromJson, Lean.ToExpr

/-- 実験の run（GitHub が振った番号と、実行し直しの回数）。 -/
structure RunId where
  id : ℕ
  attempt : ℕ
  deriving DecidableEq, Inhabited, Lean.FromJson, Lean.ToExpr

/-- データの項目の、名前、型、件数、1 件の形。表のデータでは、列が項目に当たる。 -/
structure Field where
  /-- 項目の名前 -/
  name : String
  type : String
  /-- 件数 -/
  count : ℕ
  shape : List ℕ
  deriving DecidableEq, Inhabited, Lean.FromJson, Lean.ToExpr

/-- 宣言するデータセット。 -/
structure DeclaredDataset where
  name : String
  /-- URL またはパス -/
  location : String
  /-- ファイルの SHA-256 -/
  checksum : String
  /-- データの項目（名前、型、件数、1 件の形） -/
  fields : List Field
  deriving DecidableEq, Inhabited

/-- 実験の前にダウンロードしたデータセットのファイル。path は、手元のパス。 -/
structure ObservedDatasetFile where
  /-- ダウンロード元の URL またはパス -/
  location : String
  /-- ファイルの SHA-256 -/
  checksum : String
  /-- 表のファイル（"table"）か、配列のファイル（"arrays"）か -/
  kind : String
  /-- データの項目（名前、型、件数、1 件の形） -/
  fields : List Field
  path : String
  /-- ファイルを置いたフォルダ -/
  folder : String
  /-- 表のファイルでは、行ごとの、値を決まった形の JSON に直したものの SHA-256。配列のファイルでは、配列ごとの、値のバイト列の SHA-256（宣言した順） -/
  rows : List String
  deriving DecidableEq, Inhabited, Lean.FromJson, Lean.ToExpr

/-- 実験の前にダウンロードしたファイル（モデル、推論サーバーのアーカイブ）。 -/
structure ObservedFile where
  /-- ダウンロード元の URL またはパス -/
  location : String
  /-- ファイルの SHA-256 -/
  checksum : String
  deriving DecidableEq, Inhabited, Lean.FromJson, Lean.ToExpr

/-- 宣言するモデル。 -/
structure DeclaredModel where
  /-- 重みの URL またはパス（識別子、revision） -/
  location : String
  /-- ファイルの SHA-256 -/
  checksum : String
  deriving DecidableEq, Inhabited

/-- 観測した、言語、依存ライブラリ、実行の値。項目は、DeclaredCode と同じ。 -/
structure ObservedCode where
  /-- 自分で書く実験コードの言語の、処理系の名前と版（実験のコマンドで起動するものが先頭） -/
  languages : List String
  /-- 依存ライブラリの名前と版 -/
  dependencies : List (String × String)
  /-- git から入れたライブラリの、名前、取得元、commit -/
  gitDependencies : List (List String)
  /-- 実験の前に実行する準備のコマンド -/
  setupCommand : List String
  /-- 実験を実行するコマンド -/
  command : List String
  /-- 環境変数の名前と値 -/
  environmentVariables : List (String × String)
  /-- 実験のプロセスが読み込んだ共有ライブラリのうち、依存ライブラリにも、言語の処理系にも、OS にも入っていないもの（ファイルの場所） -/
  unknownLibraries : List String
  deriving DecidableEq, Inhabited, Lean.FromJson, Lean.ToExpr

/-- 記録した値。 -/
structure ObservedValue where
  /-- ファイルなら手元のパス、メモリの値なら memory（中身を読めない値は memory@<アドレス>。同じオブジェクトだけが同じ値になる） -/
  location : String
  /-- 中身の SHA-256（ファイル、文字列、bytes、配列。読めなければ none） -/
  checksum : Option String
  /-- 数の値（数でなければ none） -/
  number : Option ℚ
  /-- 表や辞書の値の、項目の名前（ほかは空） -/
  fields : List String
  deriving DecidableEq, Inhabited, Lean.FromJson, Lean.ToExpr

/-- 実験コードの関数の、1 回の呼び出し（OS レベルの観測）。
arguments は、渡された値のうち、settings に入らないもの（並びは要素に分ける）。raised は、例外で抜けたか。
乱数生成器は、実験コードの関数が、引数 seed から作って返したもの。process は、呼び出しが起きたプロセスの番号。 -/
structure Call where
  /-- 関数の名前（ファイルの名前.関数の名前。メソッドは、ファイルの名前.クラスの名前.メソッドの名前） -/
  function : String
  /-- 引数のうち、値が数、文字列、真偽、None のものの、名前と値（JSON の表記） -/
  settings : List (String × String)
  /-- settings のうち値が数のものの、名前と値 -/
  numericSettings : List (String × ℚ)
  arguments : List ObservedValue
  /-- 戻り値（並びは要素に分ける。例外で抜けたら空） -/
  returned : List ObservedValue
  raised : Bool
  /-- その呼び出しの中で読んだファイル（一部だけ読んだものも含む） -/
  reads : List ObservedValue
  /-- その呼び出しの中で書いたファイル -/
  writes : List ObservedValue
  /-- 渡された乱数生成器の、作ったときのシード（渡されていなければ none） -/
  seed : Option ℕ
  /-- 渡された乱数生成器の、型の名前（渡されていなければ none） -/
  generator : Option String
  process : ℕ
  /-- 記録全体の中での、呼び出しの始まりの順番（0 から） -/
  order : ℕ
  /-- 引数を読めたか（読めなければ、settings、numericSettings、arguments は空） -/
  argumentsRead : Bool
  deriving DecidableEq, Inhabited, Lean.FromJson, Lean.ToExpr

/-- 呼び出しに渡されたもの（引数と、読んだファイル）。 -/
abbrev Call.inputs (c : Call) : List ObservedValue := c.arguments ++ c.reads

/-- フォルダの読み書き（OS レベルの観測）。operation は "read" か "write"。fileCount は、その関数が、そのフォルダで読み書きしたファイルの数（読み込みは、中身をすべて読んだもの）。 -/
structure FolderOperation where
  operation : String
  /-- フォルダ -/
  folder : String
  /-- 読み書きした関数の名前 -/
  function : String
  fileCount : ℕ
  deriving DecidableEq, Inhabited, Lean.FromJson, Lean.ToExpr

/-- 宣言する数。exactly は、ちょうどその数。atMost は、その数以下（実行中に決まる繰り返しの上限）。 -/
inductive DeclaredCount where
  | exactly (n : ℕ)
  | atMost (n : ℕ)
  deriving DecidableEq, Inhabited

/-- 宣言する、フォルダの読み書き。 -/
structure FolderUse where
  /-- フォルダ -/
  folder : String
  /-- 読み書きしてよい関数と、ファイルの数 -/
  functions : List (String × DeclaredCount)
  deriving DecidableEq, Inhabited

/-- 宣言する実装（実験コードの関数か、クラスのメソッド）。どの仕様 S を実装したかを、名前で指す。 -/
structure DeclaredImplementation where
  /-- 実験コードの中の名前（ファイルの名前.関数の名前。メソッドは、ファイルの名前.クラスの名前.メソッドの名前） -/
  name : String
  /-- 実験コードのファイル -/
  file : String
  /-- 仕様 S の入力に当たる引数の名前（仕様 S の入力の順） -/
  inputs : List String
  /-- 仕様 S の名前 -/
  specification : String
  /-- 引数（設定値）の名前と値（JSON の表記） -/
  settings : List (String × String)
  /-- 証明が頼ってよい外部のクレートの名前（Rust の実装でなければ空）。中で使われるクレートは、書かなくてよい -/
  crates : List String
  deriving DecidableEq, Inhabited

/-! ## 検証器が出す値の型 -/

/-- 仕様 S の検査の結果。 -/
structure SpecificationCheck where
  /-- 仕様が Lean を通ったか -/
  built : Bool
  /-- 仕様が頼る、Library の下以外の、中身の無い宣言 -/
  declarationsOutsideLibrary : List String
  /-- 仕様が名前で指すライブラリの部品のうち、実験の環境に無いもの -/
  namesMissingFromLibrary : List String
  deriving DecidableEq, Inhabited, Lean.FromJson, Lean.ToExpr

/-- 型の検証の結果。reason は、"fail" のときの理由。 -/
structure TypeCheck where
  /-- "pass"（型の対応表で、すべて対応する）か "fail" -/
  verdict : String
  reason : String
  deriving DecidableEq, Inhabited, Lean.FromJson, Lean.ToExpr

/-- 値の範囲の検証の結果。notChecked は、見なかった仕様の条件と、その訳。 -/
structure RangeCheck where
  /-- "pass"（仕様 S の範囲と、実験コードの範囲が同じ）か "fail" -/
  verdict : String
  reason : String
  notChecked : List String
  deriving DecidableEq, Inhabited, Lean.FromJson, Lean.ToExpr

/-- 構成の検証の結果。forwardedToJudge は、機械的に決まらず、LLM as a judge に回したもの。 -/
structure ConfigurationCheck where
  /-- 仕様 S の構成で指定したもののうち、実験コードに無いもの -/
  missingFromCode : List String
  /-- 実験コードが呼ぶものと読む環境変数のうち、仕様 S の構成に無いもの（共通の一覧にあるものを除く） -/
  outsideConfiguration : List String
  forwardedToJudge : List String
  deriving DecidableEq, Inhabited, Lean.FromJson, Lean.ToExpr

/-- 振る舞いの検証の結果。 -/
structure BehaviorCheck where
  /-- 失敗を、例外として投げず、例外の値も出力に入れずに隠す書き方 -/
  hiddenFailures : List String
  /-- 宣言した経路の外の副作用（グローバル変数と環境変数の書き換え） -/
  undeclaredSideEffects : List String
  deriving DecidableEq, Inhabited, Lean.FromJson, Lean.ToExpr

/-- LLM の判定。 -/
structure CodeJudgement where
  /-- "pass"（仕様 S に反していない）、"fail"、"inconclusive"、"unobtained"（判定が取れなかった）のどれか -/
  verdict : String
  reason : String
  deriving DecidableEq, Inhabited, Lean.FromJson, Lean.ToExpr

/-- 仕様 S 1 つと、その実験コードについての、検証器の結果。 -/
structure CodeCheck where
  /-- 実装の名前 -/
  implementation : String
  /-- 実装が指す、仕様 S の名前 -/
  specification : String
  /-- 仕様 S の検査の結果 -/
  specificationCheck : SpecificationCheck
  /-- 実装の宣言が指定した場所（ファイル、関数）に、この工程の実験コードがあるか -/
  codeLocationFound : Bool
  /-- 型の検証の結果 -/
  typeCheck : TypeCheck
  /-- 値の範囲の検証の結果 -/
  rangeCheck : RangeCheck
  /-- 構成の検証の結果 -/
  configurationCheck : ConfigurationCheck
  /-- 振る舞いの検証の結果 -/
  behaviorCheck : BehaviorCheck
  /-- LLM as a judge の判定 -/
  judgement : CodeJudgement
  deriving DecidableEq, Inhabited, Lean.FromJson, Lean.ToExpr

/-- 定理が頼る、外部の関数か型（Lean では、名前と型だけがあり、中身は無い）。 -/
structure External where
  /-- Lean での名前。証明せずに受け入れた自作の関数が呼ぶ外部の関数は、Lean に無いので空 -/
  name : String
  /-- Rust での名前 -/
  rustName : String
  /-- 直接の依存のクレートの名前（中で使われるクレートのものは、それを使う直接の依存のクレート。Rust の標準ライブラリは core、alloc、std） -/
  crate : String
  deriving DecidableEq, Inhabited, Lean.FromJson, Lean.ToExpr

/-- 定理が頼る、中身の分からない関数を包む自作の関数（つなぎの関数が受け取る trait の実装のメソッドと、Lean に変換できない外部の関数の呼び出しを、切り出したもの）。
境目の形の定理があるものは、渡すだけであることを Lean で証明している。無いものは、証明せずに受け入れている。 -/
structure AcceptedFunction where
  /-- Lean での名前 -/
  name : String
  /-- Rust での名前 -/
  rustName : String
  /-- 呼ぶ外部の関数と、渡す値（Rust のコードから機械的に読んだもの） -/
  call : String
  /-- 受け取った引数の名前（受け取った順） -/
  received : List String
  /-- 外部の関数に渡す値の、元の引数の名前（渡す順） -/
  passed : List String
  /-- 外部の関数の呼び出しのほかの文 -/
  otherStatements : List String
  /-- 受け取った値を、そのままの順で外部の関数に渡し、結果をそのまま返すことの、境目の形（InterfaceContract）の定理の名前。証明できていなければ空 -/
  interfaceTheorem : String
  /-- 仕様 S に反していないかの、LLM as a judge の判定 -/
  judgement : CodeJudgement
  deriving DecidableEq, Inhabited, Lean.FromJson, Lean.ToExpr

/-- Rust の実装 1 つについての、証明の検査の結果。 -/
structure ImplementationProof where
  /-- 実装の名前 -/
  implementation : String
  /-- 実装が指す、仕様 S の名前 -/
  specification : String
  /-- 仕様 S の検査の結果 -/
  specificationCheck : SpecificationCheck
  /-- 定理の名前 -/
  theoremName : String
  /-- 定理の形。部品の形（ImplementationContract）、つなぎの形（PipelineContract）、どちらでもなければ空 -/
  form : String
  /-- 定理の式 -/
  statement : String
  /-- 定理の式が使う、証明のファイルの定義（Rust の値と仕様 S の値の対応など） -/
  definitions : List String
  /-- 定理が頼る公理 -/
  axioms : List String
  /-- 定理が頼る公理のうち、外部の関数と型 -/
  externals : List External
  /-- 定理が頼る公理のうち、証明せずに受け入れた自作の関数 -/
  accepted : List AcceptedFunction
  /-- Rust から変換し直した Lean が、commit したものと同じか -/
  convertedAgain : Bool
  /-- 証明できていない理由。証明できていれば空 -/
  unprovedReasons : List String
  /-- 定理の式が使う、Rust の値と仕様 S の値の対応が正しいかの、LLM as a judge の判定 -/
  judgement : CodeJudgement
  /-- 定理が頼る外部のクレート（名前と版）。直接の依存のクレートと、その中で使われるクレート -/
  crates : List String
  /-- 定理が頼る、Rust の標準ライブラリのクレート -/
  standardLibrary : List String
  deriving DecidableEq, Inhabited, Lean.FromJson, Lean.ToExpr

/-- agent のログの照合の結果。 -/
structure AgentLogCheck where
  toolCallCount : ℕ
  /-- hook の値が付いていない道具の呼び出しの数 -/
  unanchoredToolCallCount : ℕ
  /-- hook が足した値のうち、積み上がったログと合わないものの数 -/
  mismatchedAnchorCount : ℕ
  /-- ログのブランチの、書き換えと削除の数 -/
  rewriteCount : ℕ
  /-- 実験の run の起動より後に、ログのブランチに足された数 -/
  pushCountAfterRunStart : ℕ
  /-- 照合したブラックリストの場所 -/
  checkedLocations : List String
  /-- 照合したブラックリストの、行ごとのハッシュ値 -/
  checkedRowHashes : List String
  /-- checkedRowHashes のうち、道具の戻り値に現れた行のもの -/
  viewedRowHashes : List String
  /-- 検索の MCP ツールが返した文献（識別子と版） -/
  searchResults : List String
  /-- 検索の MCP ツールを通さずに文献を取得した呼び出しの数 -/
  retrievalsOutsideSearch : ℕ
  /-- 利用者の発言にある URL（識別子と版に直したもの） -/
  userUrls : List String
  deriving DecidableEq, Inhabited, Lean.FromJson, Lean.ToExpr

/-- プロンプトのひな形の照合。 -/
structure PromptTemplateCheck where
  /-- 照合に使ったひな形の文の SHA-256 -/
  templateChecksum : String
  /-- ひな形の中の、データを入れる印 -/
  placeholder : String
  /-- 照合した（呼び出しに渡されたデータの並び、プロンプト）の組 -/
  pairs : List (List ObservedValue × ObservedValue)
  /-- 照合した組のうち、ひな形にデータを埋め込んだものとプロンプトが一致しない組 -/
  mismatched : List (List ObservedValue × ObservedValue)
  deriving DecidableEq, Inhabited, Lean.FromJson, Lean.ToExpr

/-- 取り出しの出力の照合。 -/
structure ExtractionCheck where
  /-- 取り出しの関数の名前 -/
  function : String
  /-- 照合した出力 -/
  outputs : List ObservedValue
  /-- 出力のうち、空でなく、どの文も、それを書いた呼び出しに渡されたもの（引数、読んだファイル）の文であるもの -/
  fromInputs : List ObservedValue
  deriving DecidableEq, Inhabited, Lean.FromJson, Lean.ToExpr

/-- 状態が 200 のやりとりごとに、リクエストの messages に、chat template を当てたものを、モデルの入力のプロンプトと比べた結果。 -/
structure ChatTemplateCheck where
  /-- 当てた chat template の SHA-256 -/
  templateChecksum : String
  /-- 当てたときの思考の有無 -/
  thinking : Bool
  responseCount : ℕ
  /-- 合わなかったプロンプトの数 -/
  mismatchedPromptCount : ℕ
  deriving DecidableEq, Inhabited, Lean.FromJson, Lean.ToExpr

/-- モデルの層。kind は層の種類、size は大きさ。 -/
structure Layer where
  kind : String
  size : List ℕ
  deriving DecidableEq, Inhabited, Lean.FromJson, Lean.ToExpr

/-- 学習の関数の呼び出しの値。 -/
structure TrainingCheck where
  /-- 学習の関数の名前 -/
  function : String
  /-- その呼び出しに渡されたデータの鍵 -/
  data : List String
  /-- エポックごとの、入力の行 -/
  epochRows : List (List Row)
  deriving DecidableEq, Inhabited, Lean.FromJson, Lean.ToExpr

/-- 環境との相互作用の関数の、呼び出しごとの値。 -/
structure InteractionCheck where
  /-- 環境との相互作用の関数の名前 -/
  function : String
  /-- 渡された環境の値の SHA-256 -/
  environment : String
  /-- 入力の項目の名前と値 -/
  inputs : List (String × ℚ)
  deriving DecidableEq, Inhabited, Lean.FromJson, Lean.ToExpr

/-- リモート実行の値。 -/
structure RemoteRun where
  /-- 計算機に送ったコードのチェックサム -/
  sentCodeChecksum : String
  /-- 宣言した commit のコードのチェックサム（検証器が計算する） -/
  declaredCodeChecksum : String
  /-- 計算機の作業の場所の最初のファイルのチェックサム -/
  initialWorkspaceFiles : List String
  /-- 送ったコードのファイルのチェックサム -/
  sentCodeFiles : List String
  /-- workflow を動かす計算機が受け取った記録のチェックサム -/
  returnedChecksum : String
  /-- 別の計算機の側で計算した記録のチェックサム -/
  remoteChecksum : String
  deriving DecidableEq, Inhabited, Lean.FromJson, Lean.ToExpr

/-- 推論の関数の呼び出しごとの、モデルの重みの SHA-256（呼び出しの前と後）と、推論のモード（"train" か "eval"）。 -/
structure ModelState where
  /-- 推論の関数の名前 -/
  function : String
  /-- 呼び出しの前の、モデルの重みの SHA-256 -/
  before : String
  /-- 呼び出しの後の、モデルの重みの SHA-256 -/
  after : String
  /-- 推論のモード（"train" か "eval"） -/
  mode : String
  deriving DecidableEq, Inhabited, Lean.FromJson, Lean.ToExpr

/-- selective inference 検証器の結果。 -/
structure SelectiveCheck where
  /-- 統計的評価の関数の名前 -/
  function : String
  /-- 選択を条件付けて補正しているか -/
  corrected : Bool
  deriving DecidableEq, Inhabited, Lean.FromJson, Lean.ToExpr

/-- 論文の照合の結果。buildCommit は、論文のビルドの run の commit。 -/
structure PaperCheck where
  /-- 論文のファイル -/
  source : String
  buildCommit : String
  /-- ビルドに使った論文のファイルが、論文のビルドの run の commit のものと同じか -/
  sourceMatchesBuildCommit : Bool
  /-- ビルドの commit から見て、判定の結果（formal/judgement.json）を最後に変えた commit -/
  judgedCommit : String
  /-- 論文の文と、指す節（ツリーの根からの T と C の名前の並び）の組 -/
  sentences : List (String × String)
  /-- 節を指さない文と、ツリーに無い名前を指す文 -/
  unpointedSentences : List String
  /-- 論文が使う埋め込みごとの、ビルドに使った定義の書く文字の SHA-256（埋め込みの名前との組） -/
  embeddedValueChecksums : List (String × String)
  /-- 論文が使う埋め込みごとの、判定の値のファイルから作り直した書く文字の SHA-256（埋め込みの名前との組） -/
  judgedValueChecksums : List (String × String)
  /-- 宣言の値の埋め込み（文と鍵の組）のうち、文が指す節の下の C の Lean の式に、鍵の先頭の名前（宣言の名前）が出てこないもの -/
  unboundDeclaredValues : List (String × String)
  /-- 本文（著者の欄と文献の一覧を除く）に、埋め込み以外で書かれた数 -/
  writtenNumbers : List String
  /-- 判定が偽の節 -/
  falseNodes : List String
  /-- 否定の形で書いた文（指す節の否定を述べる文） -/
  negatedSentences : List String
  /-- main の書き換え（force push）と削除の数 -/
  mainRewriteCount : ℕ
  deriving DecidableEq, Inhabited, Lean.FromJson, Lean.ToExpr

/-- 論文の文ごとの、LLM の判定。 -/
structure PaperJudgement where
  /-- 論文の文 -/
  sentence : String
  /-- "pass"（文が、指す節の Lean の式と値の意味のとおりに書かれている）、"fail"、"inconclusive" のどれか -/
  verdict : String
  reason : String
  deriving DecidableEq, Inhabited, Lean.FromJson, Lean.ToExpr

/-- 取得した文献のファイル。 -/
structure Literature where
  /-- 識別子と版 -/
  source : String
  /-- ファイルの SHA-256 -/
  checksum : String
  deriving DecidableEq, Inhabited, Lean.FromJson, Lean.ToExpr

/-- 文献から読んだ記載。 -/
structure LiteratureEntry where
  /-- 文献の識別子と版 -/
  source : String
  /-- 場所 -/
  location : String
  /-- 記載 -/
  content : String
  /-- 表の行と列の見出し（表でなければ空） -/
  headers : List String
  deriving DecidableEq, Inhabited, Lean.FromJson, Lean.ToExpr

/-- 文献についての判定。aspect は、"meaning"（引用した文が、宣言した意味を支える）、
"claim"（引用した文が、論文の主張を支える）のどれか。 -/
structure LiteratureJudgement where
  /-- 記載の場所 -/
  location : String
  aspect : String
  /-- "pass"（そのとおり）、"fail"、"inconclusive" のどれか -/
  verdict : String
  deriving DecidableEq, Inhabited, Lean.FromJson, Lean.ToExpr

/-- 文献との照合。aspect は、"comparison"（この研究のデータ、評価器、指標と、文献がその数を出したときのもの）、"source"（取得元とチェックサム）、
"declaration"、"code"（引用する研究の宣言、実験コードとの比較）のどれか。 -/
structure LiteratureComparison where
  /-- 記載の場所 -/
  location : String
  aspect : String
  /-- 違う項目 -/
  differingItems : List String
  deriving DecidableEq, Inhabited, Lean.FromJson, Lean.ToExpr

/-! ## 宣言する値の型 -/

/-- 計算機の OS、CPU、メモリ、GPU、台数。 -/
structure Environment where
  /-- OS の名前 -/
  osName : String
  /-- OS の版 -/
  osVersion : String
  /-- カーネルのリリース -/
  kernelRelease : String
  /-- CPU の型 -/
  cpuModel : String
  /-- CPU の命令セット -/
  cpuArchitecture : String
  /-- 物理コア数 -/
  physicalCoreCount : ℕ
  /-- 論理 CPU 数 -/
  logicalCpuCount : ℕ
  /-- メモリ（GiB） -/
  memoryGibibytes : ℕ
  /-- GPU の名前 -/
  gpuNames : List String
  /-- ノード数 -/
  nodeCount : ℕ
  deriving DecidableEq, Inhabited, Lean.FromJson, Lean.ToExpr

/-- 並列数。 -/
structure Parallelism where
  /-- スレッド数 -/
  threadCount : ℕ
  /-- プロセス数 -/
  processCount : ℕ
  /-- GPU の数 -/
  gpuCount : ℕ
  deriving DecidableEq, Inhabited, Lean.FromJson, Lean.ToExpr

/-- プロセスの実行中に測った、最大の値。 -/
structure SampledUsage where
  /-- メモリ使用量（MiB） -/
  peakMemoryMebibytes : ℕ
  /-- スレッド数 -/
  peakThreadCount : ℕ
  /-- プロセス数 -/
  peakProcessCount : ℕ
  /-- GPU を使うプロセスの数 -/
  peakGpuProcessCount : ℕ
  deriving DecidableEq, Inhabited, Lean.FromJson, Lean.ToExpr

/-- CPU の型と物理コア数。 -/
structure Cpu where
  /-- CPU の型 -/
  model : String
  /-- 物理コア数 -/
  physicalCoreCount : ℕ
  deriving DecidableEq, Inhabited

/-- 計算機の種類。OS の名前と版、CPU の命令セット、論理 CPU 数、メモリ、GPU の名前、ノード数は、提供元が公表している値。 -/
structure MachineType where
  /-- OS の名前 -/
  osName : String
  /-- OS の版 -/
  osVersion : String
  /-- CPU の命令セット -/
  cpuArchitecture : String
  /-- 論理 CPU 数 -/
  logicalCpuCount : ℕ
  /-- メモリ（GiB） -/
  memoryGibibytes : ℕ
  /-- GPU の名前 -/
  gpuNames : List String
  /-- ノード数 -/
  nodeCount : ℕ
  /-- 提供元が公表している CPU -/
  publishedCpus : List Cpu
  /-- 提供元が公表していない、これまでの記録にある CPU -/
  recordedCpus : List Cpu
  /-- これまでの記録にあるカーネルのリリース -/
  recordedKernelReleases : List String
  deriving DecidableEq, Inhabited

/-- 宣言する計算機。own は、自前の計算機。service は、外部サービスの計算機。 -/
inductive DeclaredMachine where
  | own (machineType : MachineType)
  | service (machineType : MachineType)
  deriving DecidableEq, Inhabited

/-- ハードウェア・OS について宣言する値。 -/
structure DeclaredHardwareAndOs where
  /-- 宣言した計算機（自前の計算機か、外部サービスの計算機） -/
  machine : DeclaredMachine
  /-- 宣言したメモリ使用量の上限（MiB） -/
  memoryUsageLimitMebibytes : ℕ
  /-- 宣言した並列数 -/
  parallelism : Parallelism
  /-- リモート実行（workflow を動かす計算機から別の計算機にコードを送って実験を動かすこと）をするかどうか -/
  remote : Bool
  deriving DecidableEq, Inhabited

/-- 言語、依存ライブラリ、実行の値。 -/
structure DeclaredCode where
  /-- 自分で書く実験コードの言語の、処理系の名前と版（実験のコマンドで起動するものが先頭） -/
  languages : List String
  /-- 依存ライブラリの名前と版 -/
  dependencies : List (String × String)
  /-- git から入れたライブラリの、名前、取得元、commit -/
  gitDependencies : List (List String)
  /-- 実験の前に実行する準備のコマンド -/
  setupCommand : List String
  /-- 実験を実行するコマンド -/
  command : List String
  /-- 環境変数の名前と値 -/
  environmentVariables : List (String × String)
  deriving DecidableEq, Inhabited

/-- 場所のブラックリスト。 -/
structure Blacklist where
  /-- 場所（URL またはパス） -/
  locations : List String
  /-- 中身の、行ごとのハッシュ値 -/
  rowHashes : List String
  deriving DecidableEq, Inhabited

/-- 読み込みについて宣言する値。 -/
structure DeclaredLoad where
  /-- 読み込みの関数 -/
  implementation : DeclaredImplementation
  /-- 呼び出しの数 -/
  callCount : DeclaredCount
  /-- 説明変数の項目 -/
  features : List String
  /-- 目的変数の項目 -/
  targets : List String
  /-- 正解のファイルの手元のパス（正解が別のファイルでなければ none） -/
  answerFile : Option String
  /-- 評価指標の関数の名前（評価指標の計算の宣言と同じ値） -/
  evaluationFunctions : List String
  /-- テストデータのブラックリスト（分割の関数があれば空） -/
  testData : Blacklist
  deriving DecidableEq, Inhabited

/-- データセットの取り出し・生成について宣言する値。 -/
structure DeclaredGeneration where
  /-- データセットの取り出し・生成の関数 -/
  implementation : DeclaredImplementation
  /-- 呼び出しの数 -/
  callCount : DeclaredCount
  /-- 生成するデータの件数と項目 -/
  fields : List Field
  /-- 正解の項目 -/
  answerFields : List String
  /-- 正解を入力に受け取ってよい関数（評価指標の関数、正解から観測を作る環境の関数） -/
  answerReaders : List String
  /-- 正解のブラックリスト -/
  answers : Blacklist
  /-- シード（乱数を使わなければ none） -/
  seed : Option ℕ
  /-- 乱数生成器の名前（乱数を使わなければ none） -/
  generator : Option String
  deriving DecidableEq, Inhabited

/-- データセットの統計量の計算について宣言する値。 -/
structure DeclaredStatisticsComputation where
  /-- データセットの統計量の計算の関数 -/
  implementation : DeclaredImplementation
  deriving DecidableEq, Inhabited

/-- 前処理について宣言する値。 -/
structure DeclaredPreprocess where
  /-- 前処理の関数 -/
  implementation : DeclaredImplementation
  /-- 呼び出しの数 -/
  callCount : DeclaredCount
  /-- シード（乱数を使わなければ none） -/
  seed : Option ℕ
  /-- 乱数生成器の名前（乱数を使わなければ none） -/
  generator : Option String
  deriving DecidableEq, Inhabited

/-- 分割について宣言する値。 -/
structure DeclaredSplit where
  /-- 分割の関数 -/
  implementation : DeclaredImplementation
  /-- 呼び出しの数 -/
  callCount : DeclaredCount
  /-- 宣言した割合から決まる、訓練データの件数 -/
  trainCount : ℕ
  /-- 宣言した割合から決まる、テストデータの件数 -/
  testCount : ℕ
  /-- テストデータのブラックリスト -/
  testData : Blacklist
  /-- シード（乱数を使わなければ none） -/
  seed : Option ℕ
  /-- 乱数生成器の名前（乱数を使わなければ none） -/
  generator : Option String
  deriving DecidableEq, Inhabited

/-- 初期化について宣言する値。 -/
structure DeclaredInitialize where
  /-- 初期化の関数 -/
  implementation : DeclaredImplementation
  /-- モデルの構造（層の種類と大きさ） -/
  layers : List Layer
  /-- シード（乱数を使わなければ none） -/
  seed : Option ℕ
  /-- 乱数生成器の名前（乱数を使わなければ none） -/
  generator : Option String
  deriving DecidableEq, Inhabited

/-- 学習について宣言する値（関数の側）。epochFunction は、学習の関数の中で、1 エポックごとに呼ぶ実験コードの関数の名前。
最適化手法と損失関数は、仕様 S の構成に書く。 -/
structure DeclaredTraining where
  /-- 学習の関数 -/
  implementation : DeclaredImplementation
  epochFunction : String
  /-- シード（乱数を使わなければ none） -/
  seed : Option ℕ
  /-- 乱数生成器の名前（乱数を使わなければ none） -/
  generator : Option String
  deriving DecidableEq, Inhabited

/-- 学習の設定値。 -/
structure DeclaredTrainingSettings where
  /-- 引数（設定値） -/
  settings : List (String × String)
  /-- エポック数 -/
  epochs : DeclaredCount
  /-- 設定値をその場で生成する探索の、設定値の名前と範囲（下限、上限）。探索でなければ none -/
  ranges : Option (List (String × ℚ × ℚ))
  deriving DecidableEq, Inhabited

/-- モデル選択について宣言する値。 -/
structure DeclaredSelection where
  /-- モデル選択の関数（設定値に、選択の基準の指標の名前を置く） -/
  implementation : DeclaredImplementation
  /-- 試行の関数 -/
  trialFunction : String
  /-- 試行の回数 -/
  trialCount : DeclaredCount
  /-- 選択の基準の指標が大きいほどよいか -/
  maximize : Bool
  deriving DecidableEq, Inhabited

/-- モデルの統合について宣言する値。 -/
structure DeclaredCombination where
  /-- モデルの統合の関数 -/
  implementation : DeclaredImplementation
  /-- 1 回の統合に渡すモデルの数 -/
  modelCount : ℕ
  deriving DecidableEq, Inhabited

/-- 保存と読み込みについて宣言する値。 -/
structure DeclaredSaveLoad where
  /-- 保存の関数（引数に保存先のパス、仕様 S） -/
  save : DeclaredImplementation
  /-- 読み込みの関数の名前 -/
  load : String
  /-- 保存先のパス -/
  path : String
  /-- 保存する時点（エポック数） -/
  epoch : ℕ
  deriving DecidableEq, Inhabited

/-- 推論について宣言する値。 -/
structure DeclaredInference where
  /-- 推論の関数 -/
  implementation : DeclaredImplementation
  /-- 推論のモード（"train" か "eval"） -/
  mode : String
  /-- 目的変数の項目（読み込みの宣言と同じ値。目的変数の無いデータセットでは空） -/
  targets : List String
  /-- シード（乱数を使わなければ none） -/
  seed : Option ℕ
  /-- 乱数生成器の名前（乱数を使わなければ none） -/
  generator : Option String
  deriving DecidableEq, Inhabited

/-- 推論サーバーについて宣言する値。 -/
structure DeclaredInferenceServer where
  /-- アーカイブのファイルの SHA-256 -/
  archiveChecksum : String
  /-- 実行コマンドと引数 -/
  command : List String
  /-- 並列数 -/
  parallelism : Parallelism
  /-- メモリ使用量の上限（MiB） -/
  memoryUsageLimitMebibytes : ℕ
  /-- コンテキスト長 -/
  contextLength : ℕ
  /-- リクエストの同時処理数 -/
  concurrentRequestCount : ℕ
  /-- chat template の SHA-256 -/
  chatTemplateChecksum : String
  /-- 思考の有無 -/
  thinking : Bool
  deriving DecidableEq, Inhabited

/-- プロンプトのひな形。 -/
structure PromptTemplate where
  /-- ひな形の文の SHA-256 -/
  templateChecksum : String
  /-- ひな形の中の、データを入れる印 -/
  placeholder : String
  deriving DecidableEq, Inhabited

/-- プロンプトの作成について宣言する値。 -/
structure DeclaredPromptCreation where
  /-- プロンプトの作成の関数 -/
  implementation : DeclaredImplementation
  /-- プロンプトのフォルダに書く関数と、ファイルの数 -/
  promptWrites : FolderUse
  /-- ひな形（使わなければ none） -/
  template : Option PromptTemplate
  /-- 系列（1 問）ごとの呼び出しの上限（宣言しなければ none） -/
  perSeriesLimit : Option ℕ
  deriving DecidableEq, Inhabited

/-- 宣言する LLM の送り先。selfHosted は、自前ホスト（検証機構が起動する推論サーバー）。service は、外部サービス。 -/
inductive DeclaredLlmEndpoint where
  | selfHosted (address : String)
  | service (address : String)
  deriving DecidableEq, Inhabited

/-- LLM の呼び出しについて宣言する値（関数の側）。 -/
structure DeclaredLlmCall where
  /-- LLM を呼び出す関数 -/
  implementation : DeclaredImplementation
  /-- プロンプトのフォルダから読む関数と、ファイルの数 -/
  promptReads : FolderUse
  /-- レスポンスのフォルダに書く関数と、ファイルの数 -/
  responseWrites : FolderUse
  /-- 送り先（自前ホストか、外部サービス） -/
  endpoint : DeclaredLlmEndpoint
  /-- 実験のプロセスが接続してよい相手（住所、番号） -/
  connections : List (String × ℕ)
  /-- 呼び出しの数 -/
  requestCount : DeclaredCount
  /-- 系列（1 問）ごとの呼び出しの上限（宣言しなければ none） -/
  perSeriesLimit : Option ℕ
  deriving DecidableEq, Inhabited

/-- LLM の設定値。 -/
structure DeclaredLlmSettings where
  /-- リクエストの欄（messages を除く。モデルの名前、出力の上限など） -/
  request : List (String × String)
  /-- 推論サーバーが応答かログに載せるサンプリングの設定値 -/
  sampling : List String
  /-- シード（乱数を使わなければ none） -/
  seed : Option ℕ
  /-- 推論サーバーが応答に載せる版（乱数を使わなければ none） -/
  serverVersion : Option String
  deriving DecidableEq, Inhabited

/-- 取り出しについて宣言する値。 -/
structure DeclaredExtract where
  /-- 取り出しの関数 -/
  implementation : DeclaredImplementation
  /-- レスポンスのフォルダから読む関数と、ファイルの数 -/
  responseReads : FolderUse
  /-- 出力のフォルダに書く関数と、ファイルの数 -/
  outputWrites : FolderUse
  /-- 出力の数（取り出せなかったものも含む） -/
  outputCount : DeclaredCount
  /-- 系列（1 問）ごとの呼び出しの上限（宣言しなければ none） -/
  perSeriesLimit : Option ℕ
  deriving DecidableEq, Inhabited

/-- 出力の後処理について宣言する値。 -/
structure DeclaredPostprocess where
  /-- 出力の後処理の関数 -/
  implementation : DeclaredImplementation
  /-- 呼び出しの数 -/
  callCount : DeclaredCount
  /-- 系列（1 問）ごとの呼び出しの上限（宣言しなければ none） -/
  perSeriesLimit : Option ℕ
  /-- シード（乱数を使わなければ none） -/
  seed : Option ℕ
  /-- 乱数生成器の名前（乱数を使わなければ none） -/
  generator : Option String
  deriving DecidableEq, Inhabited

/-- 環境との相互作用について宣言する値。environmentArgument と inputsArgument は、環境と入力を渡す引数の名前。 -/
structure DeclaredInteraction where
  /-- 環境との相互作用の関数 -/
  implementation : DeclaredImplementation
  environmentArgument : String
  inputsArgument : String
  /-- 環境ごとの呼び出しの上限 -/
  callLimit : ℕ
  /-- 入力の項目の名前と範囲（下限、上限） -/
  inputRanges : List (String × ℚ × ℚ)
  /-- 観測の項目 -/
  observedFields : List String
  /-- シード（乱数を使わなければ none） -/
  seed : Option ℕ
  /-- 乱数生成器の名前（乱数を使わなければ none） -/
  generator : Option String
  deriving DecidableEq, Inhabited

/-- 評価指標の計算について宣言する値。 -/
structure DeclaredEvaluate where
  /-- 評価指標の関数 -/
  implementation : DeclaredImplementation
  /-- 呼び出しの数 -/
  callCount : DeclaredCount
  /-- 評価指標を計算できなかった出力に与える値 -/
  failedValue : ℚ
  /-- artifact の出力のうち、評価指標の値の名前 -/
  output : String
  /-- artifact の出力のうち、評価指標を計算できたかどうかの並びの名前 -/
  flagOutput : String
  /-- 実験の出力のファイル -/
  outputFile : String
  /-- 実験の出力のファイルに書いてよい関数 -/
  outputWriters : List String
  deriving DecidableEq, Inhabited

/-- 集計について宣言する値。 -/
structure DeclaredAggregate where
  /-- 集計の関数 -/
  implementation : DeclaredImplementation
  /-- 呼び出しの数 -/
  callCount : DeclaredCount
  /-- 集計の方法（入力の値から、集計値を計算する式） -/
  compute : List ℚ → ℚ
  /-- 浮動小数点の丸めの差として許す幅 -/
  tolerance : ℚ
  /-- 本番の run の数 -/
  runCount : ℕ
  /-- artifact の出力のうち、集計値の名前 -/
  output : String
  /-- 実験の出力のファイル -/
  outputFile : String
  /-- 実験の出力のファイルに書いてよい関数 -/
  outputWriters : List String
  deriving Inhabited

/-- 統計的評価について宣言する値。 -/
structure DeclaredStatisticalEvaluation where
  /-- 統計的評価の関数 -/
  implementation : DeclaredImplementation
  /-- 呼び出しの数 -/
  callCount : DeclaredCount
  /-- 検定の前に選んだ候補の数（選んでいなければ none） -/
  candidateCount : Option ℕ
  deriving DecidableEq, Inhabited

/-- 判定の結果。 -/
structure JudgedTargetClaims where
  /-- 判定の結果（ターゲット主張の Lean の式、値、判定）を置いた commit -/
  commit : String
  deriving DecidableEq, Inhabited

/-- 論文。 -/
structure DeclaredPaper where
  /-- 論文のファイル -/
  source : String
  /-- メインの主張（ツリーの根の T）の名前 -/
  mainClaim : String
  deriving DecidableEq, Inhabited

/-- 使う文献。 -/
structure DeclaredLiterature where
  /-- 識別子と版 -/
  source : String
  /-- ファイルの SHA-256 -/
  checksum : String
  /-- 利用者が渡した文献か -/
  givenByUser : Bool
  deriving DecidableEq, Inhabited

/-- 記載の種類。 -/
inductive EntryKind where
  | table | sentence | formula | figure | code
  deriving DecidableEq, Inhabited

/-- 参照する記載。 -/
structure DeclaredEntry where
  /-- 場所（表の行と列、本文の文、数式、図） -/
  location : String
  /-- 記載の種類（表、本文の文、数式、図、コード） -/
  kind : EntryKind
  /-- 記載（値、引用する文、定義） -/
  content : String
  /-- 記載の意味（対象、指標、条件。表なら、行と列の見出し） -/
  meaning : List String
  deriving DecidableEq, Inhabited

/-- 文献の用途。 -/
inductive Purpose where
  | comparison | definition | source | setting | claim | difference | specification
  deriving DecidableEq, Inhabited

/-- 用途。 -/
structure DeclaredUse where
  /-- 文献の用途 -/
  purpose : Purpose
  /-- 設定値の出典のときは、宣言した設定値。仕様の出どころのときは、仕様 S が指す場所（<仕様>.origin）。ほかは空 -/
  value : String
  /-- 引用する研究との違いを言うときの、違いの項目（ほかは空） -/
  differences : List String
  deriving DecidableEq, Inhabited

/-- 推論サーバーについて観測した値。 -/
structure ServerRecord where
  /-- 検証機構が起動したときに応答した場所（scheme、住所、番号） -/
  address : String
  /-- 実験の前にダウンロードしたアーカイブ -/
  archive : ObservedFile
  /-- 実行コマンドと引数 -/
  command : List String
  /-- 並列数の値 -/
  parallelism : Parallelism
  /-- プロセスの実行中に測った最大の値 -/
  sampledUsage : SampledUsage
  /-- プロセスの最大メモリ使用量（MiB） -/
  maxMemoryMebibytes : ℕ
  /-- 問い合わせまたは出力で答えたコンテキスト長 -/
  contextLength : ℕ
  /-- 問い合わせまたは出力で答えたリクエストの同時処理数 -/
  concurrentRequestCount : ℕ
  /-- 読み込んだと答えたパスのファイル（フォルダなら中のすべてのファイル）のチェックサム -/
  loadedModelChecksum : String
  /-- 処理したリクエストの数（出力のうち、宣言した形の行の数） -/
  processedRequestCount : ℕ
  /-- chat template の照合の結果 -/
  chatTemplateCheck : ChatTemplateCheck
  deriving DecidableEq, Inhabited, Lean.FromJson, Lean.ToExpr

/-- 中継が記録した、LLM の API との 1 回のやりとり。 -/
structure Exchange where
  /-- そのリクエストを送った実験コードの関数 -/
  function : String
  /-- 送り先 -/
  upstream : String
  /-- リクエストの欄（messages を除く）の名前と値 -/
  settings : List (String × String)
  /-- リクエストのプロンプトの文の SHA-256 -/
  prompt : String
  /-- HTTP の状態 -/
  status : ℕ
  /-- レスポンスの文の SHA-256（状態が 200 でなければ、空の文の SHA-256） -/
  response : String
  /-- レスポンスのモデルの名前 -/
  model : String
  /-- 推論サーバーの応答に載るサンプリングの設定値 -/
  sampling : List String
  /-- 推論サーバーの応答に載るシード（載らなければ none） -/
  seed : Option ℕ
  /-- 推論サーバーの応答に載る版（載らなければ none） -/
  serverVersion : Option String
  /-- コンテキスト長に達して生成を打ち切ったか -/
  truncated : Bool
  /-- キャッシュから使い回したトークンの数 -/
  cachedTokenCount : ℕ
  /-- プロンプトの行のうち、正解だけにある行の数 -/
  answerLineCount : ℕ
  deriving DecidableEq, Inhabited, Lean.FromJson, Lean.ToExpr

/-! ## Lean に渡された記録 -/

/-- 観測したプロセス（OS レベルの観測）。parent は親のプロセス（実験の最初のプロセスなら none）。
started と ended は、起動と終了の時点（それまでに始まった呼び出しの数。呼び出しの order と同じ数え方）。 -/
structure ObservedProcess where
  process : ℕ
  parent : Option ℕ
  started : ℕ
  ended : ℕ
  deriving DecidableEq, Inhabited, Lean.FromJson, Lean.ToExpr

/-- 検証器から Lean に渡された値のすべて（verification/values.json に書き、判定のときに Lean が読む）。declaredCommit だけは、宣言の値。 -/
structure Record where
  /-- 実験の run の artifact -/
  artifact : Artifact
  /-- 取得した artifact の digest -/
  downloadedArtifactDigest : String
  /-- 宣言した commit -/
  declaredCommit : String
  /-- workflow ファイルが checkout した commit -/
  verifiedCommit : String
  /-- 値の元になった実験の run（実験の run が artifact に書いたもの） -/
  run : RunId
  /-- 実験の run の時の宣言のチェックサム -/
  declarationChecksumAtExperimentRun : String
  /-- 検証の時の宣言のチェックサム -/
  declarationChecksumAtVerification : String
  /-- 計算機が返した値 -/
  environment : Environment
  /-- 並列数の値 -/
  parallelism : Parallelism
  /-- 実験のプロセスの実行中に測った最大の値 -/
  sampledUsage : SampledUsage
  /-- 実験のプロセスの最大メモリ使用量（MiB） -/
  maxMemoryMebibytes : ℕ
  /-- リモート実行の値（していなければ none） -/
  remoteRun : Option RemoteRun
  /-- 観測した言語、依存ライブラリ、実行の値 -/
  code : ObservedCode
  /-- 実験の前にダウンロードしたデータセットのファイル -/
  datasetDownloads : List ObservedDatasetFile
  /-- 実験の前にダウンロードしたモデルのファイル -/
  modelDownloads : List ObservedFile
  /-- 実験コードの関数の呼び出し（OS レベルの観測） -/
  calls : List Call
  /-- 実験のプロセスと、その子孫のプロセス -/
  processes : List ObservedProcess
  /-- フォルダの読み書き（OS レベルの観測） -/
  folderOperations : List FolderOperation
  /-- ファイルごとの、書いた関数の名前 -/
  fileWriters : List (String × List String)
  /-- 実験のプロセスが接続した相手（住所、番号） -/
  connections : List (String × ℕ)
  codeChecks : List CodeCheck
  /-- Rust の実装の、証明の検査の結果 -/
  proofs : List ImplementationProof
  /-- Cargo.lock にある外部のクレート（名前と版） -/
  lockedCrates : List String
  /-- 推論サーバーについて観測した値 -/
  server : ServerRecord
  /-- 中継が記録した、LLM の API とのやりとり -/
  exchanges : List Exchange
  /-- プロンプトのひな形の照合 -/
  promptTemplateChecks : List PromptTemplateCheck
  /-- 取り出しの出力の照合 -/
  extractionChecks : List ExtractionCheck
  /-- artifact の出力のうち、数の並びの値の、名前と値 -/
  outputs : List (String × List ℚ)
  /-- artifact の出力のうち、真偽の並びの値の、名前と値 -/
  outputFlags : List (String × List Bool)
  /-- 本番の run の数（失敗した run も含む） -/
  experimentRunCount : ℕ
  /-- agent のログの照合の結果 -/
  agentLog : AgentLogCheck
  /-- 値の鍵ごとの、行（行に分けられる値だけ） -/
  rows : List (String × List Row)
  /-- モデルの鍵（重みの SHA-256）ごとの構造 -/
  modelStructures : List (String × List Layer)
  /-- 学習の関数の、呼び出しごとの値 -/
  trainingChecks : List TrainingCheck
  /-- 環境との相互作用の関数の、呼び出しごとの値 -/
  interactionChecks : List InteractionCheck
  /-- 試行の場所ごとの、選択の基準の指標の値 -/
  trialScores : List (String × ℚ)
  /-- 保存の関数の呼び出しごとの、その時点のエポック数 -/
  saveEpochs : List (String × ℕ)
  /-- 推論の関数の呼び出しごとの、モデルの重みと推論のモード -/
  modelStates : List ModelState
  /-- selective inference 検証器の結果 -/
  selectiveChecks : List SelectiveCheck
  /-- 論文の照合の結果 -/
  paperCheck : PaperCheck
  /-- 論文の文ごとの、LLM の判定 -/
  paperJudgements : List PaperJudgement
  /-- 取得した文献のファイル -/
  literatureDownloads : List Literature
  literatureEntries : List LiteratureEntry
  literatureJudgements : List LiteratureJudgement
  literatureComparisons : List LiteratureComparison
  deriving Lean.FromJson, Lean.ToExpr

end MlReliabilityConditions
