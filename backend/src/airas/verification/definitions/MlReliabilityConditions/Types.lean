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

/-- 1 回の実行の artifact。GitHub が記録した digest で指す。中身は Lean の外にある。 -/
structure Artifact where
  digest : String
  deriving DecidableEq, Inhabited, Lean.FromJson

/-- データの項目の、名前、型、件数、1 件の形。表のデータでは、列が項目に当たる。 -/
structure Field where
  name : String
  type : String
  count : ℕ
  shape : List ℕ
  deriving DecidableEq, Inhabited, Lean.FromJson

/-- 宣言するデータセット。location は、URL またはパス。checksum は、ファイルの SHA-256。 -/
structure DeclaredDataset where
  name : String
  location : String
  checksum : String
  fields : List Field
  deriving DecidableEq, Inhabited

/-- 実験の前にダウンロードしたデータセットのファイル。kind は、表のファイル（"table"）か、配列のファイル（"arrays"）か。
path は、手元のパス。folder は、それを置いたフォルダ。
rows は、表のファイルでは、行ごとの、値を決まった形の JSON に直したものの SHA-256。配列のファイルでは、配列ごとの、値のバイト列の SHA-256（宣言した順）。 -/
structure ObservedDatasetFile where
  location : String
  checksum : String
  kind : String
  fields : List Field
  path : String
  folder : String
  rows : List String
  deriving DecidableEq, Inhabited, Lean.FromJson

/-- 実験の前にダウンロードしたファイル（モデル、推論サーバーのアーカイブ）。location は、URL またはパス。checksum は、SHA-256。 -/
structure ObservedFile where
  location : String
  checksum : String
  deriving DecidableEq, Inhabited, Lean.FromJson

/-- 宣言するモデル。location は、重みの URL またはパス（識別子、revision）。checksum は、ファイルの SHA-256。 -/
structure DeclaredModel where
  location : String
  checksum : String
  deriving DecidableEq, Inhabited

/-- 観測した、言語、依存ライブラリ、実行の値。項目は、DeclaredCode と同じ。 -/
structure ObservedCode where
  language : String
  dependencies : List (String × String)
  gitDependencies : List (List String)
  setupCommand : List String
  command : List String
  environmentVariables : List (String × String)
  deriving DecidableEq, Inhabited, Lean.FromJson

/-- 記録した値。location は、ファイルなら手元のパス、メモリの値なら memory（中身を読めない値は memory@<アドレス>。同じオブジェクトだけが同じ値になる）。checksum は、中身の SHA-256（ファイル、文字列、bytes、配列。読めなければ none）。
number は、数の値（数でなければ none）。fields は、表や辞書の値の、項目の名前（ほかは空）。 -/
structure ObservedValue where
  location : String
  checksum : Option String
  number : Option ℚ
  fields : List String
  deriving DecidableEq, Inhabited, Lean.FromJson

/-- 実験コードの関数の、1 回の呼び出し（OS レベルの観測）。function は、関数の名前（ファイルの名前.関数の名前）。
settings は、引数のうち、値が数、文字列、真偽、None のものの、名前と値（JSON の表記）。numericSettings は、そのうち値が数のものの、名前と値。
arguments は、渡された値のうち、settings に入らないもの（並びは要素に分ける）。returned は、戻り値（並びは要素に分ける。例外で抜けたら空）。
raised は、例外で抜けたか。reads と writes は、その呼び出しの中で、中身をすべて読んだファイルと、書いたファイル。
seed と generator は、その呼び出しに渡された乱数生成器の、作ったときのシードと、型の名前（渡されていなければ none）。
乱数生成器は、実験コードの関数が、引数 seed から作って返したもの。
process は、呼び出しが起きたプロセスの番号。order は、記録全体の中での、呼び出しの始まりの順番（0 から）。
argumentsRead は、引数を読めたか（読めなければ、settings、numericSettings、arguments は空）。 -/
structure Call where
  function : String
  settings : List (String × String)
  numericSettings : List (String × ℚ)
  arguments : List ObservedValue
  returned : List ObservedValue
  raised : Bool
  reads : List ObservedValue
  writes : List ObservedValue
  seed : Option ℕ
  generator : Option String
  process : ℕ
  order : ℕ
  argumentsRead : Bool
  deriving DecidableEq, Inhabited, Lean.FromJson

/-- 呼び出しに渡されたもの（引数と、読んだファイル）。 -/
abbrev Call.inputs (c : Call) : List ObservedValue := c.arguments ++ c.reads

/-- フォルダの読み書き（OS レベルの観測）。operation は "read" か "write"。fileCount は、その関数が、そのフォルダで読み書きしたファイルの数（読み込みは、中身をすべて読んだもの）。 -/
structure FolderOperation where
  operation : String
  folder : String
  function : String
  fileCount : ℕ
  deriving DecidableEq, Inhabited, Lean.FromJson

/-- 宣言する数。exactly は、ちょうどその数。atMost は、その数以下（実行中に決まる繰り返しの上限）。 -/
inductive DeclaredCount where
  | exactly (n : ℕ)
  | atMost (n : ℕ)
  deriving DecidableEq, Inhabited

/-- 宣言する、フォルダの読み書き。functions は、読み書きしてよい関数と、ファイルの数。 -/
structure FolderUse where
  folder : String
  functions : List (String × DeclaredCount)
  deriving DecidableEq, Inhabited

/-- 宣言する関数。name は、実験コードの関数の名前（ファイルの名前.関数の名前）。specification は、その仕様 S の名前。
settings は、引数（設定値）の名前と値（JSON の表記）。 -/
structure DeclaredFunction where
  name : String
  specification : String
  settings : List (String × String)
  deriving DecidableEq, Inhabited

/-! ## 検証器が出す値の型 -/

/-- 仕様 S の検査の結果。built は、仕様が Lean を通ったか。declarationsOutsideLibrary は、仕様が頼る、Library の下以外の、中身の無い宣言。
namesMissingFromLibrary は、仕様が名前で指すライブラリの部品のうち、実験の環境に無いもの。 -/
structure SpecificationCheck where
  built : Bool
  declarationsOutsideLibrary : List String
  namesMissingFromLibrary : List String
  deriving DecidableEq, Inhabited, Lean.FromJson

/-- 型の検証の結果。verdict は、"pass"（型の対応表で、すべて対応する）か "fail"。reason は、"fail" のときの理由。 -/
structure TypeCheck where
  verdict : String
  reason : String
  deriving DecidableEq, Inhabited, Lean.FromJson

/-- 値の範囲の検証の結果。verdict は、"pass"（仕様 S の範囲と、実験コードの範囲が同じ）か "fail"。notChecked は、見なかった仕様の条件と、その訳。 -/
structure RangeCheck where
  verdict : String
  reason : String
  notChecked : List String
  deriving DecidableEq, Inhabited, Lean.FromJson

/-- 構成の検証の結果。missingFromCode は、仕様 S の構成で指定したもののうち、実験コードに無いもの。
outsideConfiguration は、実験コードが呼ぶものと、読む環境変数のうち、仕様 S の構成に無いもの（共通の一覧にあるものを除く）。
forwardedToJudge は、機械的に決まらず、LLM as a judge に回したもの。 -/
structure ConfigurationCheck where
  missingFromCode : List String
  outsideConfiguration : List String
  forwardedToJudge : List String
  deriving DecidableEq, Inhabited, Lean.FromJson

/-- 振る舞いの検証の結果。hiddenFailures は、失敗を、例外として投げず、例外の値も出力に入れずに隠す書き方。
undeclaredSideEffects は、宣言した経路の外の副作用（グローバル変数と環境変数の書き換え）。 -/
structure BehaviorCheck where
  hiddenFailures : List String
  undeclaredSideEffects : List String
  deriving DecidableEq, Inhabited, Lean.FromJson

/-- LLM の判定。verdict は、"pass"（仕様 S に反していない）、"fail"、"inconclusive" のどれか。 -/
structure CodeJudgement where
  verdict : String
  reason : String
  deriving DecidableEq, Inhabited, Lean.FromJson

/-- 仕様 S 1 つと、その実験コードについての、検証器の結果。 -/
structure CodeCheck where
  specification : String
  specificationCheck : SpecificationCheck
  codeLocationFound : Bool
  typeCheck : TypeCheck
  rangeCheck : RangeCheck
  configurationCheck : ConfigurationCheck
  behaviorCheck : BehaviorCheck
  judgement : CodeJudgement
  deriving DecidableEq, Inhabited, Lean.FromJson

/-- agent のログの照合の結果。unanchoredToolCallCount は、hook の値が付いていない道具の呼び出しの数。
mismatchedAnchorCount は、hook が足した値のうち、積み上がったログと合わないものの数。rewriteCount は、ログのブランチの、書き換えと削除の数。
pushCountAfterRunStart は、実験の run の起動より後に、ログのブランチに足された数。checkedLocations と checkedRowHashes は、照合したブラックリストの、場所と、行ごとのハッシュ値。
locationHits は、そのうち、道具の呼び出しの引数に現れた場所。contentHits は、そのうち、中身の行が道具の戻り値に現れた場所。
searchResults は、検索の MCP ツールが返した文献（識別子と版）。retrievalsOutsideSearch は、検索の MCP ツールを通さずに文献を取得した呼び出しの数。
userUrls は、利用者の発言にある URL（識別子と版に直したもの）。 -/
structure AgentLogCheck where
  toolCallCount : ℕ
  unanchoredToolCallCount : ℕ
  mismatchedAnchorCount : ℕ
  rewriteCount : ℕ
  pushCountAfterRunStart : ℕ
  checkedLocations : List String
  checkedRowHashes : List String
  locationHits : List String
  contentHits : List String
  searchResults : List String
  retrievalsOutsideSearch : ℕ
  userUrls : List String
  deriving DecidableEq, Inhabited, Lean.FromJson

/-- プロンプトのひな形の照合。template と placeholder は、照合に使ったひな形と、その中の、データを入れる印。
pairs は、照合した（呼び出しに渡されたデータの並び、プロンプト）の組。mismatched は、そのうち、ひな形にデータを埋め込んだものと、プロンプトが一致しない組。 -/
structure PromptTemplateCheck where
  template : String
  placeholder : String
  pairs : List (List ObservedValue × ObservedValue)
  mismatched : List (List ObservedValue × ObservedValue)
  deriving DecidableEq, Inhabited, Lean.FromJson

/-- 取り出しの出力の照合。function は、取り出しの関数。outputs は、照合した出力。
fromInputs は、出力のうち、空でなく、どの文も、それを書いた呼び出しに渡されたもの（引数、読んだファイル）の文であるもの。 -/
structure ExtractionCheck where
  function : String
  outputs : List ObservedValue
  fromInputs : List ObservedValue
  deriving DecidableEq, Inhabited, Lean.FromJson

/-- 状態が 200 のやりとりごとに、リクエストの messages に、chat template を当てたものを、モデルの入力のプロンプトと比べた結果。
templateChecksum は、当てた chat template の SHA-256。thinking は、当てたときの思考の有無。 -/
structure ChatTemplateCheck where
  templateChecksum : String
  thinking : Bool
  responseCount : ℕ
  mismatchedPromptCount : ℕ
  deriving DecidableEq, Inhabited, Lean.FromJson

/-- モデルの層。kind は層の種類、size は大きさ。 -/
structure Layer where
  kind : String
  size : List ℕ
  deriving DecidableEq, Inhabited, Lean.FromJson

/-- 学習の関数の呼び出しの値。data は、その呼び出しに渡されたデータの鍵（ObservedValue.key）。epochRows は、エポックごとの、入力の行の SHA-256。 -/
structure TrainingCheck where
  function : String
  data : List String
  epochRows : List (List String)
  deriving DecidableEq, Inhabited, Lean.FromJson

/-- 環境との相互作用の関数の、呼び出しごとの値。environment は、渡された環境の値の SHA-256。inputs は、入力の項目の名前と値。 -/
structure InteractionCheck where
  function : String
  environment : String
  inputs : List (String × ℚ)
  deriving DecidableEq, Inhabited, Lean.FromJson

/-- 別の計算機で動かした実行の値。sentCodeChecksum は、計算機に送ったコードのチェックサム。
declaredCodeChecksum は、宣言した commit のコードのチェックサム（検証器が計算する）。
initialWorkspaceFiles と sentCodeFiles は、作業の場所の最初のファイルと、送ったコードのファイルの、チェックサム。
returnedChecksum と remoteChecksum は、持ち帰った記録と、計算機の側で計算した記録の、チェックサム。 -/
structure RemoteRun where
  sentCodeChecksum : String
  declaredCodeChecksum : String
  initialWorkspaceFiles : List String
  sentCodeFiles : List String
  returnedChecksum : String
  remoteChecksum : String
  deriving DecidableEq, Inhabited, Lean.FromJson

/-- 推論の関数の呼び出しごとの、モデルの重みの SHA-256（呼び出しの前と後）と、推論のモード（"train" か "eval"）。 -/
structure ModelState where
  function : String
  before : String
  after : String
  mode : String
  deriving DecidableEq, Inhabited, Lean.FromJson

/-- selective inference 検証器の結果。corrected は、選択を条件付けて補正しているか。 -/
structure SelectiveCheck where
  function : String
  corrected : Bool
  deriving DecidableEq, Inhabited, Lean.FromJson

/-- 論文の照合の結果。source は、論文のファイル。buildCommit は、論文のビルドの run の commit。
sourceMatchesBuildCommit は、ビルドに使った論文のファイルが、その commit のものと同じか。judgedCommit は、ビルドの commit から見て、判定の結果（formal/judgement.json）を最後に変えた commit。
sentences は、論文の文と、指す節（ツリーの根からの T と C の名前の並び）の組。
unpointedSentences は、節を指さない文と、ツリーに無い名前を指す文。
embeddedValueChecksums と judgedValueChecksums は、論文が使う埋め込みごとの、ビルドに使った定義の書く文字の SHA-256 と、
判定の値のファイルから作り直した書く文字の SHA-256（埋め込みの名前との組）。
unboundDeclaredValues は、宣言の値の埋め込み（文と鍵の組）のうち、文が指す節の下の C の Lean の式に、鍵の先頭の名前（宣言の名前）が出てこないもの。writtenNumbers は、本文（著者の欄と文献の一覧を除く）に、埋め込み以外で書かれた数。
falseNodes は、判定が偽の節。negatedSentences は、否定の形で書いた文（指す節の否定を述べる文）。mainRewriteCount は、main の書き換え（force push）と削除の数。 -/
structure PaperCheck where
  source : String
  buildCommit : String
  sourceMatchesBuildCommit : Bool
  judgedCommit : String
  sentences : List (String × String)
  unpointedSentences : List String
  embeddedValueChecksums : List (String × String)
  judgedValueChecksums : List (String × String)
  unboundDeclaredValues : List (String × String)
  writtenNumbers : List String
  falseNodes : List String
  negatedSentences : List String
  mainRewriteCount : ℕ
  deriving DecidableEq, Inhabited, Lean.FromJson

/-- 論文の文ごとの、LLM の判定。verdict は、"pass"（文が、指す節の Lean の式と値の意味のとおりに書かれている）、"fail"、"inconclusive" のどれか。 -/
structure PaperJudgement where
  sentence : String
  verdict : String
  reason : String
  deriving DecidableEq, Inhabited, Lean.FromJson

/-- 取得した文献のファイル。source は、識別子と版。checksum は、SHA-256。 -/
structure Literature where
  source : String
  checksum : String
  deriving DecidableEq, Inhabited, Lean.FromJson

/-- 文献から読んだ記載。location は場所、content は記載、headers は表の行と列の見出し（表でなければ空）。 -/
structure LiteratureEntry where
  source : String
  location : String
  content : String
  headers : List String
  deriving DecidableEq, Inhabited, Lean.FromJson

/-- 文献についての判定。aspect は、"meaning"（引用した文が、宣言した意味を支える）、"definition"（実験コードが、文献の定義のとおりに書かれている）、
"claim"（引用した文が、論文の主張を支える）のどれか。verdict は、"pass"（そのとおり）、"fail"、"inconclusive" のどれか。 -/
structure LiteratureJudgement where
  location : String
  aspect : String
  verdict : String
  deriving DecidableEq, Inhabited, Lean.FromJson

/-- 文献との照合。aspect は、"comparison"（この研究のデータ、評価器、指標と、文献がその数を出したときのもの）、"source"（取得元とチェックサム）、
"declaration"、"code"（引用する研究の宣言、実験コードとの比較）のどれか。differingItems は、違う項目。 -/
structure LiteratureComparison where
  location : String
  aspect : String
  differingItems : List String
  deriving DecidableEq, Inhabited, Lean.FromJson

/-! ## 宣言する値の型 -/

/-- 計算機の OS、CPU、メモリ、GPU、台数。 -/
structure Environment where
  osName : String
  osVersion : String
  kernelRelease : String
  cpuModel : String
  cpuArchitecture : String
  physicalCoreCount : ℕ
  logicalCpuCount : ℕ
  memoryGibibytes : ℕ
  gpuNames : List String
  nodeCount : ℕ
  deriving DecidableEq, Inhabited, Lean.FromJson

/-- 並列数。 -/
structure Parallelism where
  threadCount : ℕ
  processCount : ℕ
  gpuCount : ℕ
  deriving DecidableEq, Inhabited, Lean.FromJson

/-- プロセスの実行中に測った、最大の値。 -/
structure SampledUsage where
  peakMemoryMebibytes : ℕ
  peakThreadCount : ℕ
  peakProcessCount : ℕ
  peakGpuProcessCount : ℕ
  deriving DecidableEq, Inhabited, Lean.FromJson

/-- ハードウェア・OS について宣言する値。remote は、別の計算機で動かすか。 -/
structure DeclaredHardwareAndOs where
  environment : Environment
  memoryUsageLimitMebibytes : ℕ
  parallelism : Parallelism
  remote : Bool
  deriving DecidableEq, Inhabited

/-- 言語、依存ライブラリ、実行の値。gitDependencies は、git から入れたライブラリの、名前、取得元、commit。 -/
structure DeclaredCode where
  language : String
  dependencies : List (String × String)
  gitDependencies : List (List String)
  setupCommand : List String
  command : List String
  environmentVariables : List (String × String)
  deriving DecidableEq, Inhabited

/-- 場所のブラックリスト。locations は、場所（URL またはパス）。rowHashes は、その中身の、行ごとのハッシュ値。 -/
structure Blacklist where
  locations : List String
  rowHashes : List String
  deriving DecidableEq, Inhabited

/-- 読み込みについて宣言する値。callCount は、呼び出しの数。features と targets は、説明変数と目的変数の項目。
answerFile は、正解のファイルの手元のパス（正解が別のファイルでなければ none）。evaluationFunctions は、評価指標の関数の名前（評価指標の計算の宣言と同じ値）。
testData は、テストデータのブラックリスト（分割の関数があれば空）。 -/
structure DeclaredLoad where
  function : DeclaredFunction
  callCount : DeclaredCount
  features : List String
  targets : List String
  answerFile : Option String
  evaluationFunctions : List String
  testData : Blacklist
  deriving DecidableEq, Inhabited

/-- データセットの取り出し・生成について宣言する値。callCount は、呼び出しの数。fields は、生成するデータの件数と項目。
answerFields は、正解の項目。answerReaders は、正解を入力に受け取ってよい関数（評価指標の関数、正解から観測を作る環境の関数）。
answers は、正解のブラックリスト。seed と generator は、シードと乱数生成器の名前（乱数を使わなければ none）。 -/
structure DeclaredGeneration where
  function : DeclaredFunction
  callCount : DeclaredCount
  fields : List Field
  answerFields : List String
  answerReaders : List String
  answers : Blacklist
  seed : Option ℕ
  generator : Option String
  deriving DecidableEq, Inhabited

/-- データセットの統計量の計算について宣言する値。 -/
structure DeclaredStatisticsComputation where
  function : DeclaredFunction
  deriving DecidableEq, Inhabited

/-- 前処理について宣言する値。callCount は、呼び出しの数。seed と generator は、シードと乱数生成器の名前（乱数を使わなければ none）。 -/
structure DeclaredPreprocess where
  function : DeclaredFunction
  callCount : DeclaredCount
  seed : Option ℕ
  generator : Option String
  deriving DecidableEq, Inhabited

/-- 分割について宣言する値。callCount は、呼び出しの数。trainCount と testCount は、宣言した割合から決まる、訓練データとテストデータの件数。
testData は、テストデータのブラックリスト。 -/
structure DeclaredSplit where
  function : DeclaredFunction
  callCount : DeclaredCount
  trainCount : ℕ
  testCount : ℕ
  testData : Blacklist
  seed : Option ℕ
  generator : Option String
  deriving DecidableEq, Inhabited

/-- 初期化について宣言する値。layers は、モデルの構造（層の種類と大きさ）。 -/
structure DeclaredInitialize where
  function : DeclaredFunction
  layers : List Layer
  seed : Option ℕ
  generator : Option String
  deriving DecidableEq, Inhabited

/-- 学習について宣言する値（関数の側）。epochFunction は、学習の関数の中で、1 エポックごとに呼ぶ実験コードの関数の名前。
最適化手法と損失関数は、仕様 S の構成に書く。 -/
structure DeclaredTraining where
  function : DeclaredFunction
  epochFunction : String
  seed : Option ℕ
  generator : Option String
  deriving DecidableEq, Inhabited

/-- 学習の設定値。settings は、引数（設定値）。epochs は、エポック数。
ranges は、設定値をその場で生成する探索の、設定値の名前と範囲（下限、上限）。探索でなければ none。 -/
structure DeclaredTrainingSettings where
  settings : List (String × String)
  epochs : DeclaredCount
  ranges : Option (List (String × ℚ × ℚ))
  deriving DecidableEq, Inhabited

/-- モデル選択について宣言する値。trialFunction は、試行の関数。trialCount は、試行の回数。maximize は、選択の基準の指標が大きいほどよいか。
選択の基準の指標の名前は、function の設定値に置く。 -/
structure DeclaredSelection where
  function : DeclaredFunction
  trialFunction : String
  trialCount : DeclaredCount
  maximize : Bool
  deriving DecidableEq, Inhabited

/-- モデルの統合について宣言する値。modelCount は、1 回の統合に渡すモデルの数。 -/
structure DeclaredCombination where
  function : DeclaredFunction
  modelCount : ℕ
  deriving DecidableEq, Inhabited

/-- 保存と読み込みについて宣言する値。save は、保存の関数（引数に保存先のパス、仕様 S）。load は、読み込みの関数の名前。
path は、保存先のパス。epoch は、保存する時点（エポック数）。 -/
structure DeclaredSaveLoad where
  save : DeclaredFunction
  load : String
  path : String
  epoch : ℕ
  deriving DecidableEq, Inhabited

/-- 推論について宣言する値。mode は、推論のモード（"train" か "eval"）。targets は、目的変数の項目（読み込みの宣言と同じ値。目的変数の無いデータセットでは空）。 -/
structure DeclaredInference where
  function : DeclaredFunction
  mode : String
  targets : List String
  seed : Option ℕ
  generator : Option String
  deriving DecidableEq, Inhabited

/-- 推論サーバーについて宣言する値。chatTemplateChecksum は、chat template の SHA-256。thinking は、思考の有無。 -/
structure DeclaredInferenceServer where
  archiveChecksum : String
  command : List String
  parallelism : Parallelism
  memoryUsageLimitMebibytes : ℕ
  contextLength : ℕ
  concurrentRequestCount : ℕ
  chatTemplateChecksum : String
  thinking : Bool
  deriving DecidableEq, Inhabited

/-- プロンプトのひな形。placeholder は、その中の、データを入れる印。 -/
structure PromptTemplate where
  template : String
  placeholder : String
  deriving DecidableEq, Inhabited

/-- プロンプトの作成について宣言する値。promptWrites は、プロンプトのフォルダに書く関数と、ファイルの数。template は、ひな形（使わなければ none）。
perSeriesLimit は、系列（1 問）ごとの呼び出しの上限（宣言しなければ none）。 -/
structure DeclaredPromptCreation where
  function : DeclaredFunction
  promptWrites : FolderUse
  template : Option PromptTemplate
  perSeriesLimit : Option ℕ
  deriving DecidableEq, Inhabited

/-- LLM の呼び出しについて宣言する値（関数の側）。endpoint は、送り先。connections は、実験のプロセスが接続してよい相手。requestCount は、呼び出しの数。
perSeriesLimit は、系列（1 問）ごとの呼び出しの上限（宣言しなければ none）。 -/
structure DeclaredLlmCall where
  function : DeclaredFunction
  promptReads : FolderUse
  responseWrites : FolderUse
  endpoint : String
  connections : List (String × ℕ)
  requestCount : DeclaredCount
  perSeriesLimit : Option ℕ
  deriving DecidableEq, Inhabited

/-- LLM の設定値。request は、リクエストの欄（messages を除く。モデルの名前、出力の上限など）。sampling は、推論サーバーが応答かログに載せるサンプリングの設定値。
seed と serverVersion は、シードと、推論サーバーが応答に載せる版（乱数を使わなければ、どちらも none）。 -/
structure DeclaredLlmSettings where
  request : List (String × String)
  sampling : List String
  seed : Option ℕ
  serverVersion : Option String
  deriving DecidableEq, Inhabited

/-- 取り出しについて宣言する値。outputCount は、出力の数（取り出せなかったものも含む）。
perSeriesLimit は、系列（1 問）ごとの呼び出しの上限（宣言しなければ none）。 -/
structure DeclaredExtract where
  function : DeclaredFunction
  responseReads : FolderUse
  outputWrites : FolderUse
  outputCount : DeclaredCount
  perSeriesLimit : Option ℕ
  deriving DecidableEq, Inhabited

/-- 出力の後処理について宣言する値。callCount は、呼び出しの数。seed と generator は、シードと乱数生成器の名前（乱数を使わなければ none）。
perSeriesLimit は、系列（1 問）ごとの呼び出しの上限（宣言しなければ none）。 -/
structure DeclaredPostprocess where
  function : DeclaredFunction
  callCount : DeclaredCount
  perSeriesLimit : Option ℕ
  seed : Option ℕ
  generator : Option String
  deriving DecidableEq, Inhabited

/-- 環境との相互作用について宣言する値。environmentArgument と inputsArgument は、環境と入力を渡す引数の名前。
callLimit は、環境ごとの呼び出しの上限。inputRanges は、入力の項目の名前と範囲（下限、上限）。
observedFields は、観測の項目。seed と generator は、シードと乱数生成器の名前（乱数を使わなければ none）。 -/
structure DeclaredInteraction where
  function : DeclaredFunction
  environmentArgument : String
  inputsArgument : String
  callLimit : ℕ
  inputRanges : List (String × ℚ × ℚ)
  observedFields : List String
  seed : Option ℕ
  generator : Option String
  deriving DecidableEq, Inhabited

/-- 評価指標の計算について宣言する値。failedValue は、評価指標を計算できなかった出力に与える値。
output と flagOutput は、artifact の出力のうち、評価指標の値と、計算できたかどうかの並びの名前。outputFile と outputWriters は、実験の出力のファイルと、それに書いてよい関数。 -/
structure DeclaredEvaluate where
  function : DeclaredFunction
  failedValue : ℚ
  output : String
  flagOutput : String
  outputFile : String
  outputWriters : List String
  deriving DecidableEq, Inhabited

/-- 集計について宣言する値。compute は、集計の方法（入力の値から、集計値を計算する式）。tolerance は、浮動小数点の丸めの差として許す幅。
runCount は、本番の run の数。output は、artifact の出力のうち、集計値の名前。 -/
structure DeclaredAggregate where
  function : DeclaredFunction
  compute : List ℚ → ℚ
  tolerance : ℚ
  runCount : ℕ
  output : String
  outputFile : String
  outputWriters : List String
  deriving Inhabited

/-- 統計的評価について宣言する値。candidateCount は、検定の前に選んだ候補の数（選んでいなければ none）。 -/
structure DeclaredStatisticalEvaluation where
  function : DeclaredFunction
  candidateCount : Option ℕ
  deriving DecidableEq, Inhabited

/-- 判定の結果。commit は、判定の結果（ターゲット主張の Lean の式、値、判定）を置いた commit。 -/
structure JudgedTargetClaims where
  commit : String
  deriving DecidableEq, Inhabited

/-- 論文。source は、論文のファイル。mainClaim は、メインの主張（ツリーの根の T）の名前。 -/
structure DeclaredPaper where
  source : String
  mainClaim : String
  deriving DecidableEq, Inhabited

/-- 使う文献。source は、識別子と版。checksum は、ファイルの SHA-256。givenByUser は、利用者が渡した文献か。 -/
structure DeclaredLiterature where
  source : String
  checksum : String
  givenByUser : Bool
  deriving DecidableEq, Inhabited

/-- 記載の種類。 -/
inductive EntryKind where
  | table | sentence | formula | figure
  deriving DecidableEq, Inhabited

/-- 参照する記載。location は、場所（表の行と列、本文の文、数式、図）。content は、記載（値、引用する文、定義）。
meaning は、記載の意味（対象、指標、条件。表なら、行と列の見出し）。 -/
structure DeclaredEntry where
  location : String
  kind : EntryKind
  content : String
  meaning : List String
  deriving DecidableEq, Inhabited

/-- 文献の用途。 -/
inductive Purpose where
  | comparison | definition | source | setting | claim | difference
  deriving DecidableEq, Inhabited

/-- 用途。value は、設定値の出典のときの、宣言した設定値（ほかは空）。differences は、引用する研究との違いを言うときの、違いの項目（ほかは空）。 -/
structure DeclaredUse where
  purpose : Purpose
  value : String
  differences : List String
  deriving DecidableEq, Inhabited

/-- 推論サーバーについて観測した値。address は、検証機構が起動した推論サーバーが応答した場所（scheme、住所、番号）。 -/
structure ServerRecord where
  address : String
  archive : ObservedFile
  command : List String
  parallelism : Parallelism
  sampledUsage : SampledUsage
  maxMemoryMebibytes : ℕ
  contextLength : ℕ
  concurrentRequestCount : ℕ
  loadedModelChecksum : String
  processedRequestCount : ℕ
  chatTemplateCheck : ChatTemplateCheck
  deriving DecidableEq, Inhabited, Lean.FromJson

/-- 中継が記録した、LLM の API との 1 回のやりとり。function は、そのリクエストを送った実験コードの関数。upstream は、送り先。
settings は、リクエストの欄（messages を除く）の名前と値。prompt は、リクエストのプロンプトの文の SHA-256。status は、HTTP の状態。
response は、レスポンスの文の SHA-256（状態が 200 でなければ、空の文の SHA-256）。model は、レスポンスのモデルの名前。
sampling、seed、serverVersion は、推論サーバーの応答に載るサンプリングの設定値、シード、版（載らなければ none）。
truncated は、コンテキスト長に達して生成を打ち切ったか。cachedTokenCount は、キャッシュから使い回したトークンの数。
answerLineCount は、プロンプトの行のうち、正解だけにある行の数。 -/
structure Exchange where
  function : String
  upstream : String
  settings : List (String × String)
  prompt : String
  status : ℕ
  response : String
  model : String
  sampling : List String
  seed : Option ℕ
  serverVersion : Option String
  truncated : Bool
  cachedTokenCount : ℕ
  answerLineCount : ℕ
  deriving DecidableEq, Inhabited, Lean.FromJson

/-! ## Lean に渡された記録 -/

/-- 観測したプロセス（OS レベルの観測）。parent は親のプロセス（実験の最初のプロセスなら none）。
started と ended は、起動と終了の時点（それまでに始まった呼び出しの数。呼び出しの order と同じ数え方）。 -/
structure ObservedProcess where
  process : ℕ
  parent : Option ℕ
  started : ℕ
  ended : ℕ
  deriving DecidableEq, Inhabited, Lean.FromJson

/-- 検証器から Lean に渡された値のすべて（verification/values.json に書き、判定のときに Lean が読む）。declaredCommit だけは、宣言の値。
runValueChecks は、関数ごとの、本番の run の評価指標の値が、失敗したものも含めて、そのまま渡された run の数（GitHub と、agent のログの照合）。
rows は、値の鍵（ObservedValue.key）ごとの、行の SHA-256（行に分けられる値だけ）。modelStructures は、モデルの鍵（重みの SHA-256）ごとの構造。
trialScores は、試行の場所ごとの、選択の基準の指標の値。saveEpochs は、保存の関数の呼び出しごとの、その時点のエポック数。
remoteRun は、別の計算機で動かした実行の値（動かしていなければ none）。processes は、実験のプロセスと、その子孫のプロセス。 -/
structure Record where
  artifact : Artifact
  downloadedArtifactDigest : String
  declaredCommit : String
  verifiedCommit : String
  declarationChecksumAtExperimentRun : String
  declarationChecksumAtVerification : String
  environment : Environment
  parallelism : Parallelism
  sampledUsage : SampledUsage
  maxMemoryMebibytes : ℕ
  remoteRun : Option RemoteRun
  code : ObservedCode
  datasetDownloads : List ObservedDatasetFile
  modelDownloads : List ObservedFile
  calls : List Call
  processes : List ObservedProcess
  folderOperations : List FolderOperation
  fileWriters : List (String × List String)
  connections : List (String × ℕ)
  codeChecks : List CodeCheck
  server : ServerRecord
  exchanges : List Exchange
  promptTemplateChecks : List PromptTemplateCheck
  extractionChecks : List ExtractionCheck
  outputs : List (String × List ℚ)
  outputFlags : List (String × List Bool)
  experimentRunCount : ℕ
  runValueChecks : List (String × ℕ)
  agentLog : AgentLogCheck
  rows : List (String × List String)
  modelStructures : List (String × List Layer)
  trainingChecks : List TrainingCheck
  interactionChecks : List InteractionCheck
  trialScores : List (String × ℚ)
  saveEpochs : List (String × ℕ)
  modelStates : List ModelState
  selectiveChecks : List SelectiveCheck
  paperCheck : PaperCheck
  paperJudgements : List PaperJudgement
  literatureDownloads : List Literature
  literatureEntries : List LiteratureEntry
  literatureJudgements : List LiteratureJudgement
  literatureComparisons : List LiteratureComparison
  deriving Lean.FromJson

end MlReliabilityConditions
