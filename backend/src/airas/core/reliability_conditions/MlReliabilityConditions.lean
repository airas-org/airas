import Mathlib
/-! ML研究の信頼性条件（docs/ml_reliability_conditions.md）を、Lean で定義したもの。研究によらない。

並びは、型、R の中で使う補助の定義、R の定義（D_R1〜D_R5）、共通の信頼性条件と commit の条件、小分類の順。
どの R も、D_R1〜D_R5 のどれかに引数を渡したもの。R の説明の文は、表の「条件名（検証器、D_R の番号）：検証するもの」。
小分類ごとに、まず R を、表の行と同じ順に並べ、その後に定義を置く。定義は、工程を表す文を、R の論理積としたもの。
どの定義も、先頭に commit の条件（CommitCondition）を持つ。どの定義にも入るので、共通にしている。
R は、Lean に渡された記録（record）と、文の変数の一部を受け取る。検証器が公理の行は D_R1 と D_R2、なしの行は中身の無い記号（opaque）で置く。
表で「（〜の場合）」と書いた行も、R は定義から外さない。その場合でないときは、宣言を空（none、空の並び）にし、R は真になる。 -/

namespace MlReliabilityConditions

/-! ## 共通の型 -/

/-- 1 回の実行の artifact。GitHub が記録した digest で指す。中身は Lean の外にある。 -/
structure Artifact where
  digest : String
  deriving DecidableEq, Inhabited

/-- データの項目の、名前、型、件数、1 件の形。表のデータでは、列が項目に当たる。 -/
structure Field where
  name : String
  type : String
  count : ℕ
  shape : List ℕ
  deriving DecidableEq, Inhabited

/-- 宣言するデータセット。location は、URL またはパス。checksum は、ファイルの SHA-256。 -/
structure DeclaredDataset where
  name : String
  location : String
  checksum : String
  fields : List Field
  deriving DecidableEq, Inhabited

/-- 実験の前にダウンロードしたデータセットのファイル。path は、手元のパス。folder は、それを置いたフォルダ。
rows は、行ごとの、値を決まった形の JSON に直したものの SHA-256。 -/
structure ObservedDatasetFile where
  location : String
  checksum : String
  fields : List Field
  path : String
  folder : String
  rows : List String
  deriving DecidableEq, Inhabited

/-- 実験の前にダウンロードしたファイル（モデル、推論サーバーのアーカイブ）。location は、URL またはパス。checksum は、SHA-256。 -/
structure ObservedFile where
  location : String
  checksum : String
  deriving DecidableEq, Inhabited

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
  deriving DecidableEq, Inhabited

/-- 記録した値。location は、ファイルなら手元のパス、メモリの値なら memory（中身を読めない値は memory@<アドレス>。同じオブジェクトだけが同じ値になる）。checksum は、中身の SHA-256（ファイル、文字列、bytes、配列。読めなければ none）。
number は、数の値（数でなければ none）。fields は、表や辞書の値の、項目の名前（ほかは空）。 -/
structure ObservedValue where
  location : String
  checksum : Option String
  number : Option ℚ
  fields : List String
  deriving DecidableEq, Inhabited

/-- 値を引く鍵。ファイルは場所、メモリの値は中身の SHA-256。 -/
def ObservedValue.key (v : ObservedValue) : String :=
  if v.location = "memory" then v.checksum.getD "" else v.location

/-- 長さ 0 のバイト列の SHA-256。中身が空の値は、checksum がこれである。 -/
def emptyChecksum : String := "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"

/-- 中身が空の値か。 -/
def ObservedValue.isEmpty (d : ObservedValue) : Bool := d.checksum == some emptyChecksum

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
  deriving DecidableEq, Inhabited

/-- 呼び出しに渡されたもの（引数と、読んだファイル）。 -/
abbrev Call.inputs (c : Call) : List ObservedValue := c.arguments ++ c.reads

/-- フォルダの読み書き（OS レベルの観測）。operation は "read" か "write"。fileCount は、その関数が、そのフォルダで読み書きしたファイルの数（読み込みは、中身をすべて読んだもの）。 -/
structure FolderOperation where
  operation : String
  folder : String
  function : String
  fileCount : ℕ
  deriving DecidableEq, Inhabited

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
  deriving DecidableEq, Inhabited

/-- 型の検証の結果。verdict は、"pass"（型の対応表で、すべて対応する）か "fail"。reason は、"fail" のときの理由。 -/
structure TypeCheck where
  verdict : String
  reason : String
  deriving DecidableEq, Inhabited

/-- 値の範囲の検証の結果。verdict は、"pass"（仕様 S の範囲と、実験コードの範囲が同じ）か "fail"。notChecked は、見なかった仕様の条件と、その訳。 -/
structure RangeCheck where
  verdict : String
  reason : String
  notChecked : List String
  deriving DecidableEq, Inhabited

/-- 構成の検証の結果。missingFromCode は、仕様 S の構成で指定したもののうち、実験コードに無いもの。
outsideConfiguration は、実験コードが呼ぶものと、読む環境変数のうち、仕様 S の構成に無いもの（共通の一覧にあるものを除く）。
forwardedToJudge は、機械的に決まらず、LLM as a judge に回したもの。 -/
structure ConfigurationCheck where
  missingFromCode : List String
  outsideConfiguration : List String
  forwardedToJudge : List String
  deriving DecidableEq, Inhabited

/-- 振る舞いの検証の結果。hiddenFailures は、失敗を、例外として投げず、例外の値も出力に入れずに隠す書き方。
undeclaredSideEffects は、宣言した経路の外の副作用（グローバル変数と環境変数の書き換え）。 -/
structure BehaviorCheck where
  hiddenFailures : List String
  undeclaredSideEffects : List String
  deriving DecidableEq, Inhabited

/-- LLM の判定。verdict は、"pass"（仕様 S に反していない）、"fail"、"inconclusive" のどれか。 -/
structure CodeJudgement where
  verdict : String
  reason : String
  deriving DecidableEq, Inhabited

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
  deriving DecidableEq, Inhabited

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
  deriving DecidableEq, Inhabited

/-- プロンプトのひな形の照合。template と placeholder は、照合に使ったひな形と、その中の、データを入れる印。
pairs は、照合した（呼び出しに渡されたデータの並び、プロンプト）の組。mismatched は、そのうち、ひな形にデータを埋め込んだものと、プロンプトが一致しない組。 -/
structure PromptTemplateCheck where
  template : String
  placeholder : String
  pairs : List (List ObservedValue × ObservedValue)
  mismatched : List (List ObservedValue × ObservedValue)
  deriving DecidableEq, Inhabited

/-- 取り出しの出力の照合。function は、取り出しの関数。outputs は、照合した出力。
fromInputs は、出力のうち、空でなく、どの文も、それを書いた呼び出しに渡されたもの（引数、読んだファイル）の文であるもの。 -/
structure ExtractionCheck where
  function : String
  outputs : List ObservedValue
  fromInputs : List ObservedValue
  deriving DecidableEq, Inhabited

/-- 状態が 200 のやりとりごとに、リクエストの messages に、chat template を当てたものを、モデルの入力のプロンプトと比べた結果。
templateChecksum は、当てた chat template の SHA-256。thinking は、当てたときの思考の有無。 -/
structure ChatTemplateCheck where
  templateChecksum : String
  thinking : Bool
  responseCount : ℕ
  mismatchedPromptCount : ℕ
  deriving DecidableEq, Inhabited

/-- モデルの層。kind は層の種類、size は大きさ。 -/
structure Layer where
  kind : String
  size : List ℕ
  deriving DecidableEq, Inhabited

/-- 学習の関数の呼び出しの値。data は、その呼び出しに渡されたデータの鍵（ObservedValue.key）。epochRows は、エポックごとの、入力の行の SHA-256。 -/
structure TrainingCheck where
  function : String
  data : List String
  epochRows : List (List String)
  deriving DecidableEq, Inhabited

/-- 環境との相互作用の関数の、呼び出しごとの値。environment は、渡された環境の値の SHA-256。inputs は、入力の項目の名前と値。 -/
structure InteractionCheck where
  function : String
  environment : String
  inputs : List (String × ℚ)
  deriving DecidableEq, Inhabited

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
  deriving DecidableEq, Inhabited

/-- 推論の関数の呼び出しごとの、モデルの重みの SHA-256（呼び出しの前と後）と、推論のモード（"train" か "eval"）。 -/
structure ModelState where
  function : String
  before : String
  after : String
  mode : String
  deriving DecidableEq, Inhabited

/-- selective inference 検証器の結果。corrected は、選択を条件付けて補正しているか。 -/
structure SelectiveCheck where
  function : String
  corrected : Bool
  deriving DecidableEq, Inhabited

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
  deriving DecidableEq, Inhabited

/-- 論文の文ごとの、LLM の判定。verdict は、"pass"（文が、指す節の Lean の式と値の意味のとおりに書かれている）、"fail"、"inconclusive" のどれか。 -/
structure PaperJudgement where
  sentence : String
  verdict : String
  reason : String
  deriving DecidableEq, Inhabited

/-- 取得した文献のファイル。source は、識別子と版。checksum は、SHA-256。 -/
structure Literature where
  source : String
  checksum : String
  deriving DecidableEq, Inhabited

/-- 文献から読んだ記載。location は場所、content は記載、headers は表の行と列の見出し（表でなければ空）。 -/
structure LiteratureEntry where
  source : String
  location : String
  content : String
  headers : List String
  deriving DecidableEq, Inhabited

/-- 文献についての判定。aspect は、"meaning"（引用した文が、宣言した意味を支える）、"definition"（実験コードが、文献の定義のとおりに書かれている）、
"claim"（引用した文が、論文の主張を支える）のどれか。verdict は、"pass"（そのとおり）、"fail"、"inconclusive" のどれか。 -/
structure LiteratureJudgement where
  location : String
  aspect : String
  verdict : String
  deriving DecidableEq, Inhabited

/-- 文献との照合。aspect は、"comparison"（この研究のデータ、評価器、指標と、文献がその数を出したときのもの）、"source"（取得元とチェックサム）、
"declaration"、"code"（引用する研究の宣言、実験コードとの比較）のどれか。differingItems は、違う項目。 -/
structure LiteratureComparison where
  location : String
  aspect : String
  differingItems : List String
  deriving DecidableEq, Inhabited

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
  deriving DecidableEq, Inhabited

/-- 並列数。 -/
structure Parallelism where
  threadCount : ℕ
  processCount : ℕ
  gpuCount : ℕ
  deriving DecidableEq, Inhabited

/-- プロセスの実行中に測った、最大の値。 -/
structure SampledUsage where
  peakMemoryMebibytes : ℕ
  peakThreadCount : ℕ
  peakProcessCount : ℕ
  peakGpuProcessCount : ℕ
  deriving DecidableEq, Inhabited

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
  deriving DecidableEq, Inhabited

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
  deriving DecidableEq, Inhabited

/-! ## Lean に渡された記録 -/

/-- 観測したプロセス（OS レベルの観測）。parent は親のプロセス（実験の最初のプロセスなら none）。
started と ended は、起動と終了の時点（それまでに始まった呼び出しの数。呼び出しの order と同じ数え方）。 -/
structure ObservedProcess where
  process : ℕ
  parent : Option ℕ
  started : ℕ
  ended : ℕ
  deriving DecidableEq, Inhabited

/-- 検証器から Lean に渡された値のすべて（Values.lean に書く）。declaredCommit だけは、宣言の値。
runValueChecks は、関数ごとの、本番の run の評価指標の値が、失敗したものも含めて、そのまま渡された run の数（GitHub と、agent のログの照合）。
rows は、値の鍵（ObservedValue.key）ごとの、行の SHA-256（行に分けられる値だけ）。modelStructures は、モデルの場所ごとの構造。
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

/-! ## R の中で使う補助の定義 -/

/-- 関数 f の呼び出し（呼んだ順）。 -/
abbrev Record.callsOf (record : Record) (f : String) : List Call := record.calls.filter (·.function == f)

/-- 関数 f の呼び出しのうち、p に合うもの（「データ X を受け取った関数 f の呼び出し」など）。 -/
abbrev Record.callsWhere (record : Record) (f : String) (p : Call → Prop) [DecidablePred p] : List Call :=
  (record.callsOf f).filter (fun c => decide (p c))

/-- 系列（1 問の呼び出しの並び）。自分の呼び出しがある子孫のプロセスごとに、そのプロセスの呼び出しと、
親のプロセスで、そのプロセスが動いている間に始まった呼び出しを、順に並べたもの。そうしたプロセスが無ければ、記録の呼び出し全体を 1 つの系列とする。 -/
def Record.series (record : Record) : List (List Call) :=
  match record.processes.filter (fun p => p.parent.isSome && record.calls.any (·.process == p.process)) with
  | [] => [record.calls]
  | children => children.map fun p =>
      record.calls.filter fun c => c.process == p.process
        || (some c.process == p.parent && decide (p.started ≤ c.order) && decide (c.order < p.ended))

/-- 関数 f の呼び出しごとに、同じ系列で、それより前に始まった関数 g の呼び出しが返した値を並べたもの（呼び出しの順）。 -/
def Record.earlierReturnsInSeries (record : Record) (f g : String) : List (List ObservedValue) :=
  -- 系列は呼び出しごとに作り直さず、1 回だけ作る（let を展開すると元の式）
  let series := record.series
  (record.callsOf f).map fun c =>
    (((series.find? fun s => decide (c ∈ s)).getD []).filter
      fun c' => c'.function == g && decide (c'.order < c.order)).flatMap (·.returned)

/-- 関数 f が送ったリクエスト（中継の記録）。 -/
abbrev Record.exchangesOf (record : Record) (f : String) : List Exchange := record.exchanges.filter (·.function == f)

/-- フォルダ folder を、operation（"read" か "write"）した関数と、ファイルの数。 -/
abbrev Record.operationsOn (record : Record) (operation folder : String) : List (String × ℕ) :=
  (record.folderOperations.filter (fun o => o.operation == operation && o.folder == folder)).map (fun o => (o.function, o.fileCount))

/-- 値の集まり ds の、行の SHA-256。 -/
abbrev Record.rowsOf (record : Record) (ds : List ObservedValue) : List String :=
  ds.flatMap (fun d => (List.lookup d.key record.rows).getD [])

/-- 値の鍵 keys の、行の SHA-256。 -/
abbrev Record.rowsOfKeys (record : Record) (keys : List String) : List String :=
  keys.flatMap (fun k => (List.lookup k record.rows).getD [])

/-- 仕様 s の検査の結果（検証器は、仕様の名前ごとに 1 つ作る）。 -/
abbrev Record.codeCheckOf (record : Record) (s : String) : Option CodeCheck :=
  record.codeChecks.find? (·.specification == s)

/-- 文献 source の場所 location の記載。 -/
abbrev Record.literatureEntryOf (record : Record) (source location : String) : Option LiteratureEntry :=
  record.literatureEntries.find? (fun e => e.source == source && e.location == location)

/-- 場所 location の、観点 aspect の LLM as a judge の判定。 -/
abbrev Record.literatureJudgementOf (record : Record) (location aspect : String) : Option LiteratureJudgement :=
  record.literatureJudgements.find? (fun j => j.location == location && j.aspect == aspect)

/-- 場所 location の、観点 aspect の比較。 -/
abbrev Record.literatureComparisonOf (record : Record) (location aspect : String) : Option LiteratureComparison :=
  record.literatureComparisons.find? (fun k => k.location == location && k.aspect == aspect)

/-- 宣言した数（ちょうどの数）。上限を宣言したときは none。 -/
def DeclaredCount.exactly? : DeclaredCount → Option ℕ
  | .exactly n => some n
  | .atMost _ => none

/-- 宣言した上限。ちょうどの数を宣言したときは none。 -/
def DeclaredCount.atMost? : DeclaredCount → Option ℕ
  | .exactly _ => none
  | .atMost n => some n

/-- どの i でも、xs の i 番目と ys の i 番目は P に合う（xs と ys は同じ数だけある）。 -/
abbrev ForEachIndex {α β : Type} (xs : List α) (ys : List β) (P : α → β → Prop) : Prop :=
  xs.length = ys.length ∧ ∀ p ∈ xs.zip ys, P p.1 p.2

/-- どの i でも、xs、ys、zs の i 番目は P に合う（3 つは同じ数だけある）。 -/
abbrev ForEachIndex₃ {α β γ : Type} (xs : List α) (ys : List β) (zs : List γ) (P : α → β → γ → Prop) : Prop :=
  xs.length = ys.length ∧ ys.length = zs.length ∧ ∀ p ∈ (xs.zip ys).zip zs, P p.1.1 p.1.2 p.2

/-! ## R の定義（D_R1〜D_R5）

どの R も、この 5 つのどれかに引数を渡したものである。R の前には、「どの…でも」（∀）、「どれかの…で」（∃）、
「どの i でも」（ForEachIndex）、「（…の場合）」（→）を置くことがある。
「含まれる」は、集まりを Finset（並びと重なりを問わない）、1 つの値を Multiset の {x} にして、D_R4 で書く。
並びを問わない一致は、Multiset にして、D_R3 で書く。 -/

/-- 値を観測する仕組み（D_R1 の W）。 -/
inductive ObservationWay where
  /-- プロセスの外 -/
  | outsideProcess
  /-- プロセスの起動時の受け渡し -/
  | processStart
  /-- 実行中の読み取り -/
  | whileRunning
  /-- 終了時の受け取り -/
  | processEnd
  /-- OS レベル -/
  | osLevel
  /-- プロセスの外の中継 -/
  | relay
  /-- agent の実行環境の hook -/
  | agentHook
  deriving DecidableEq, Inhabited

/-- D_R1（公理）：X の値は、W で観測され、A に記録される。 -/
opaque Recorded {σ α : Type} (store : σ) (way : ObservationWay) (value : α) : Prop

/-- D_R2（公理）：AIRAS のパーサーは、A の決められた場所から X を読み、機械的に Lean に渡す。 -/
opaque PassedToLean {σ α : Type} (store : σ) (value : α) : Prop

/-- D_R3：X は、Y と一致する。 -/
abbrev Matches {α : Type} (x y : α) : Prop := x = y

/-- D_R4：X は、Y 以下である。Y が集まりのときは、X は Y に含まれる。 -/
abbrev AtMost {α : Type} [LE α] (x y : α) : Prop := x ≤ y

/-- D_R5：X に、Y は含まれていない。 -/
abbrev NoneIn {α : Type} (xs ys : List α) : Prop := ∀ y ∈ ys, y ∉ xs

/-! ## 公理に置く記号 -/

/-- 図の場所 location から読んだ値は、記載 content と一致する。 -/
opaque FigureValueRead (location content : String) : Prop

/-! ## 共通の信頼性条件の定義

どの小分類でも同じ文で入る行（artifact の digest、仕様 S、引数、乱数、系列、agent のログ）と、commit の条件。 -/

/-- artifact からの読み取り条件（GitHub、D_R3）：取得した artifact の digest は、GitHub が記録した digest と一致する。 -/
abbrev DigestMatches (record : Record) : Prop := Matches record.downloadedArtifactDigest record.artifact.digest

namespace Specification
/-- コードの条件（Lean、D_R3）：Lean に渡された、この工程の仕様 S の検査の結果（ビルドの成否、ライブラリの外で定義した宣言の集まり、ライブラリに無い名前の集まり）は、構成、インターフェース、振る舞いをすべて定義している場合の値（成功、空、空）と一致する。 -/
abbrev complete (record : Record) (s : String) : Prop :=
  Matches ((record.codeCheckOf s).map fun k =>
      (k.specificationCheck.built, k.specificationCheck.declarationsOutsideLibrary, k.specificationCheck.namesMissingFromLibrary))
    (some (true, [], []))
/-- コードの条件（形式化の忠実性検証（機械的検証）、D_R3）：Lean に渡された、形式化の忠実性検証の「仕様 S の振る舞いで指定した場所（ファイル、関数）に、この工程の実験コードがある」の判定は、true と一致する。 -/
abbrev codeAtLocation (record : Record) (s : String) : Prop :=
  Matches ((record.codeCheckOf s).map (·.codeLocationFound)) (some true)
/-- コードの条件（形式化の忠実性検証（機械的検証）、D_R3）：Lean に渡された、形式化の忠実性検証の「この工程の実験コードの入力と出力の型注釈は、型の対応表で、仕様 S の型と対応する」の判定は、pass と一致する。 -/
abbrev typesCorrespond (record : Record) (s : String) : Prop :=
  Matches ((record.codeCheckOf s).map (·.typeCheck.verdict)) (some "pass")
/-- コードの条件（形式化の忠実性検証（機械的検証）、D_R3）：Lean に渡された、形式化の忠実性検証の「この工程の実験コードの入力と出力の値の範囲は、仕様 S の範囲と一致する」の判定は、pass と一致する。 -/
abbrev rangesMatch (record : Record) (s : String) : Prop :=
  Matches ((record.codeCheckOf s).map (·.rangeCheck.verdict)) (some "pass")
/-- コードの条件（形式化の忠実性検証（機械的検証）、D_R3）：Lean に渡された、仕様 S の構成で指定したもの（ライブラリ、部品、層の並び、設定値）のうち、この工程の実験コードに無いものの集まりは、空の集まりと一致する。 -/
abbrev configurationInCode (record : Record) (s : String) : Prop :=
  Matches ((record.codeCheckOf s).map (·.configurationCheck.missingFromCode)) (some [])
/-- コードの条件（形式化の忠実性検証（機械的検証）、D_R3）：Lean に渡された、この工程の実験コードが呼ぶものと読む環境変数のうち、仕様 S の構成に無いものの集まりは、空の集まりと一致する（値を変えない組み込みの関数など、共通の一覧にあるものを除く）。 -/
abbrev callsInConfiguration (record : Record) (s : String) : Prop :=
  Matches ((record.codeCheckOf s).map (·.configurationCheck.outsideConfiguration)) (some [])
/-- コードの条件（形式化の忠実性検証（機械的検証）、D_R3）：Lean に渡された、この工程の実験コードの失敗のうち、例外として投げず、例外の値（種類とメッセージ）を出力に入れて返してもいないものの集まりは、空の集まりと一致する。 -/
abbrev failuresReported (record : Record) (s : String) : Prop :=
  Matches ((record.codeCheckOf s).map (·.behaviorCheck.hiddenFailures)) (some [])
/-- コードの条件（形式化の忠実性検証（機械的検証）、D_R3）：Lean に渡された、この工程の実験コードの副作用のうち、宣言した経路に無いもの（グローバル変数と環境変数の書き換えを含む）の集まりは、空の集まりと一致する。 -/
abbrev sideEffectsDeclared (record : Record) (s : String) : Prop :=
  Matches ((record.codeCheckOf s).map (·.behaviorCheck.undeclaredSideEffects)) (some [])
/-- コードの条件（形式化の忠実性検証（LLM as a judge）、D_R3）：Lean に渡された、LLM as a judge の「この工程の実験コードのうち、機械検証（型、値の範囲、構成、振る舞い）が見ていない部分に、仕様 S に書かれていないデータ固有の分岐、データリーク、評価結果による選択は無く、ほかにも仕様 S に反する所は無い」の判定は、pass と一致する。 -/
abbrev judgedPass (record : Record) (s : String) : Prop :=
  Matches ((record.codeCheckOf s).map (·.judgement.verdict)) (some "pass")
end Specification

/-- コードの条件（Lean、D_R4）：関数 F のどの呼び出しでも、宣言した引数（設定値）は、Lean に渡された引数（設定値）の集まりに含まれる。 -/
abbrev SettingsMatch (record : Record) (F : DeclaredFunction) : Prop :=
  ∀ c ∈ record.callsOf F.name, AtMost F.settings.toFinset c.settings.toFinset

/-- 乱数の条件（Lean、D_R3）：関数 F のどの呼び出しでも、Lean に渡されたシードは、宣言したシードと一致する。 -/
abbrev SeedMatches (record : Record) (f : String) (seed : Option ℕ) : Prop := ∀ c ∈ record.callsOf f, Matches c.seed seed

/-- 乱数の条件（Lean、D_R3）：関数 F のどの呼び出しでも、Lean に渡された乱数生成器（ライブラリの生成器の名前）は、宣言した乱数生成器と一致する。 -/
abbrev GeneratorMatches (record : Record) (f : String) (generator : Option String) : Prop :=
  ∀ c ∈ record.callsOf f, Matches c.generator generator

/-- artifact への記録条件（Lean、D_R3）：関数 F のどの呼び出しでも、Lean に渡された、引数が読めたかどうかは、true と一致する。 -/
abbrev ArgumentsRead (record : Record) (f : String) : Prop := ∀ c ∈ record.callsOf f, Matches c.argumentsRead true

/-- 入力と出力の条件（Lean、D_R4）：どの系列でも、関数 F のどの呼び出しでも、渡された X のどの値も、同じ系列でそれより前に始まった呼び出しが返したか書いたものの集まりに含まれる。 -/
abbrev FromEarlierInSeries (record : Record) (f : String) (X : List ObservedValue) : Prop :=
  ∀ s ∈ record.series, ∀ c ∈ s, c.function = f → ∀ x ∈ c.inputs, x ∈ X →
    AtMost ({x} : Multiset ObservedValue) ((s.filter fun c' => decide (c'.order < c.order)).flatMap fun c' => c'.returned ++ c'.writes)

/-- コードの条件（Lean、D_R4）：（上限を宣言した場合）どの系列でも、Lean に渡された関数 F の呼び出しの数は、宣言した上限以下である。 -/
abbrev CallsWithinSeriesLimit (record : Record) (f : String) (n : Option ℕ) : Prop :=
  ∀ m ∈ n.toList, ∀ s ∈ record.series, AtMost (s.filter (·.function == f)).length m

/-- コードの条件（Lean、D_R4）：関数 F のどの呼び出しも、系列を合わせた呼び出しの集まりに含まれる。 -/
abbrev CallsInSeries (record : Record) (f : String) : Prop :=
  ∀ c ∈ record.callsOf f, AtMost ({c} : Multiset Call) record.series.flatten

/-- ログの改変の条件（Agentのログを検証する（ログの改変の検知）、D_R3）：Lean に渡された、ログの改変の検知の数（hook がハッシュチェーンの値を足していない道具の呼び出しの数、ログから計算し直したハッシュチェーンと合わない値の数、GitHub にあるログの書き換えと削除の数）は、どれも 0 と一致する。 -/
abbrev AgentLogIntact (record : Record) : Prop :=
  Matches (record.agentLog.unanchoredToolCallCount, record.agentLog.mismatchedAnchorCount, record.agentLog.rewriteCount) (0, 0, 0)

/-- リーク防止の条件（Agentのログを検証する（ログの改変の検知）、D_R4）：Lean に渡された、実験の run の起動より後に hook が GitHub にログを足した回数は、1 以上である。 -/
abbrev AgentLogContinues (record : Record) : Prop := AtMost 1 record.agentLog.pushCountAfterRunStart

/-- リーク防止の条件（Agentのログを検証する（ブラックリストとの照合）、D_R4）：宣言したブラックリスト B（場所、中身の行ごとのハッシュ値）は、Lean に渡された、agent のログと照合したブラックリストに含まれる。 -/
abbrev BlacklistChecked (record : Record) (B : Blacklist) : Prop :=
  AtMost (B.locations.toFinset, B.rowHashes.toFinset) (record.agentLog.checkedLocations.toFinset, record.agentLog.checkedRowHashes.toFinset)

/-- リーク防止の条件（Agentのログを検証する（ブラックリストとの照合）、D_R5）：Lean に渡された、ブラックリストとの照合で一致があった場所（道具の呼び出しの引数に現れた場所、道具の戻り値に中身の行が現れた場所）に、宣言したブラックリスト B の場所は含まれていない。 -/
abbrev BlacklistNotHit (record : Record) (B : Blacklist) : Prop :=
  NoneIn (record.agentLog.locationHits ++ record.agentLog.contentHits) B.locations

namespace FolderUse
/-- コードの条件（Lean、D_R3）：Lean に渡された、フォルダ u の operation の関数の並びは、宣言した関数の並びと一致する。 -/
abbrev functionsMatch (record : Record) (operation : String) (u : FolderUse) : Prop :=
  Matches ((record.operationsOn operation u.folder).map (·.1)) (u.functions.map (·.1))
/-- コードの条件（Lean、D_R3）：（数を宣言した場合）どの関数でも、Lean に渡された、フォルダ u の operation のファイルの数は、宣言した数と一致する。 -/
abbrev countsMatch (record : Record) (operation : String) (u : FolderUse) : Prop :=
  ∀ p ∈ (record.operationsOn operation u.folder).zip u.functions, ∀ n ∈ p.2.2.exactly?.toList, Matches p.1.2 n
/-- コードの条件（Lean、D_R4）：（上限を宣言した場合）どの関数でも、Lean に渡された、フォルダ u の operation のファイルの数は、宣言した上限以下である。 -/
abbrev countsWithinLimit (record : Record) (operation : String) (u : FolderUse) : Prop :=
  ∀ p ∈ (record.operationsOn operation u.folder).zip u.functions, ∀ n ∈ p.2.2.atMost?.toList, AtMost p.1.2 n
end FolderUse

/-! ## commit の条件 -/

namespace CommitCondition
/-- artifact への記録条件（公理、D_R1）：workflow ファイルが checkout した commit の値は、プロセスの外で観測され、artifact に記録される。 -/
abbrev checkoutRecorded (record : Record) : Prop := Recorded record.artifact .outsideProcess record.verifiedCommit
/-- artifact からの読み取り条件（公理、D_R2）：AIRAS のパーサーは、artifact の決められた場所から commit を読み、機械的に Lean に渡す。 -/
abbrev passedToLean (record : Record) : Prop := PassedToLean record.artifact record.verifiedCommit
/-- 宣言一致の条件（Lean、D_R3）：Lean に渡された commit は、宣言した commit と一致する。 -/
abbrev commitMatches (record : Record) : Prop := Matches record.verifiedCommit record.declaredCommit
/-- HARKing の条件（GitHub、D_R3）：検証の時の宣言のチェックサムは、実験の run の時の宣言のチェックサムと一致する（宣言は、実験の run が始まる前の commit に含まれている）。 -/
abbrev declarationBeforeRun (record : Record) : Prop :=
  Matches record.declarationChecksumAtVerification record.declarationChecksumAtExperimentRun
end CommitCondition

/-- commit の条件（HARKing の条件を含む）。どの定義にも入るので、共通にしている。対象の commit は、宣言した commit（record.declaredCommit）。 -/
abbrev CommitCondition (record : Record) : Prop :=
  CommitCondition.checkoutRecorded record ∧ DigestMatches record ∧ CommitCondition.passedToLean record
  ∧ CommitCondition.commitMatches record ∧ CommitCondition.declarationBeforeRun record

/-! ## ハードウェア・OS -/

/-! ### 信頼性条件の定義 -/
namespace UsesEnvironment
/-- artifact への記録条件（公理、D_R1）：実験に使われた計算機（OS の名前と版、カーネルの版、CPU と GPU のデバイス名、コア数、スレッド数、メモリの容量、台数）の値は、プロセスの外で観測され、artifact に記録される。 -/
abbrev machineRecorded (record : Record) : Prop := Recorded record.artifact .outsideProcess record.environment
/-- artifact への記録条件（公理、D_R1）：並列数（スレッド数、プロセス数、使う GPU の数）の値は、実験のプロセスの起動時の受け渡しで観測され、artifact に記録される。 -/
abbrev parallelismRecorded (record : Record) : Prop := Recorded record.artifact .processStart record.parallelism
/-- artifact への記録条件（公理、D_R1）：実験のプロセス（スレッド数、プロセス数、GPU を使うプロセスの数、メモリ使用量）の値は、実行中の読み取りで観測され、artifact に記録される。 -/
abbrev usageRecorded (record : Record) : Prop := Recorded record.artifact .whileRunning record.sampledUsage
/-- artifact への記録条件（公理、D_R1）：実験のプロセスの最大メモリ使用量の値は、終了時の受け取りで観測され、artifact に記録される。 -/
abbrev maxMemoryRecorded (record : Record) : Prop := Recorded record.artifact .processEnd record.maxMemoryMebibytes
/-- artifact への記録条件（公理、D_R1）：別の計算機で動かした実行（送ったコードとファイル、作業の場所の最初のファイル、記録のチェックサム）の値は、プロセスの外で観測され、artifact に記録される。 -/
abbrev remoteRunRecorded (record : Record) : Prop := Recorded record.artifact .outsideProcess record.remoteRun
/-- artifact からの読み取り条件（公理、D_R2）：AIRAS のパーサーは、artifact の決められた場所から記録された値を読み、機械的に Lean に渡す。 -/
abbrev passedToLean (record : Record) : Prop :=
  PassedToLean record.artifact (record.environment, record.parallelism, record.sampledUsage, record.maxMemoryMebibytes, record.remoteRun)
/-- 宣言一致の条件（Lean、D_R3）：Lean に渡された計算機の値は、宣言した計算機の値と一致する。 -/
abbrev environmentMatches (record : Record) (E : DeclaredHardwareAndOs) : Prop := Matches record.environment E.environment
/-- 宣言一致の条件（Lean、D_R3）：Lean に渡された並列数は、宣言した並列数と一致する。 -/
abbrev parallelismMatches (record : Record) (E : DeclaredHardwareAndOs) : Prop := Matches record.parallelism E.parallelism
/-- 宣言一致の条件（Lean、D_R4）：Lean に渡された実行中の値（スレッド数、プロセス数、GPU を使うプロセスの数）は、Lean に渡された並列数（スレッド数 × プロセス数、プロセス数、GPU の数）以下である。 -/
abbrev usageWithinParallelism (record : Record) : Prop :=
  AtMost (record.sampledUsage.peakThreadCount, record.sampledUsage.peakProcessCount, record.sampledUsage.peakGpuProcessCount)
    (record.parallelism.threadCount * record.parallelism.processCount, record.parallelism.processCount, record.parallelism.gpuCount)
/-- 宣言一致の条件（Lean、D_R4）：Lean に渡された実行中のメモリ使用量は、Lean に渡された最大メモリ使用量以下である。 -/
abbrev usageWithinMaxMemory (record : Record) : Prop := AtMost record.sampledUsage.peakMemoryMebibytes record.maxMemoryMebibytes
/-- 宣言一致の条件（Lean、D_R4）：Lean に渡された最大メモリ使用量は、宣言した上限以下である。 -/
abbrev maxMemoryWithinLimit (record : Record) (E : DeclaredHardwareAndOs) : Prop := AtMost record.maxMemoryMebibytes E.memoryUsageLimitMebibytes
/-- 宣言一致の条件（Lean、D_R3）：宣言した、別の計算機で動かすかどうかは、Lean に渡された、別の計算機で動かした実行があるかどうかと一致する。 -/
abbrev remoteMatches (record : Record) (E : DeclaredHardwareAndOs) : Prop := Matches E.remote record.remoteRun.isSome
/-- 宣言一致の条件（Lean、D_R3）：（別の計算機で動かす場合）計算機に送ったコードのチェックサムは、宣言した commit のコードのチェックサムと一致する。 -/
abbrev sentCodeMatches (record : Record) (E : DeclaredHardwareAndOs) : Prop :=
  E.remote = true → Matches (record.remoteRun.map (·.sentCodeChecksum)) (record.remoteRun.map (·.declaredCodeChecksum))
/-- 宣言一致の条件（Lean、D_R3）：（別の計算機で動かす場合）計算機の作業の場所の最初のファイルの集まりは、送ったコードのファイルの集まりと一致する。 -/
abbrev freshWorkspace (record : Record) (E : DeclaredHardwareAndOs) : Prop :=
  E.remote = true → Matches (record.remoteRun.map fun r => (r.initialWorkspaceFiles : Multiset String))
    (record.remoteRun.map fun r => (r.sentCodeFiles : Multiset String))
/-- 宣言一致の条件（Lean、D_R3）：（別の計算機で動かす場合）持ち帰った記録のチェックサムは、計算機の側で計算したチェックサムと一致する。 -/
abbrev returnedRecordMatches (record : Record) (E : DeclaredHardwareAndOs) : Prop :=
  E.remote = true → Matches (record.remoteRun.map (·.returnedChecksum)) (record.remoteRun.map (·.remoteChecksum))
end UsesEnvironment

/-! ### 定義 -/
/-- 計算環境 E を使用する。 -/
abbrev UsesEnvironment (record : Record) (E : DeclaredHardwareAndOs) : Prop :=
  CommitCondition record
  ∧ UsesEnvironment.machineRecorded record ∧ UsesEnvironment.parallelismRecorded record
  ∧ UsesEnvironment.usageRecorded record ∧ UsesEnvironment.maxMemoryRecorded record ∧ UsesEnvironment.remoteRunRecorded record
  ∧ DigestMatches record ∧ UsesEnvironment.passedToLean record
  ∧ UsesEnvironment.environmentMatches record E ∧ UsesEnvironment.parallelismMatches record E
  ∧ UsesEnvironment.usageWithinParallelism record ∧ UsesEnvironment.usageWithinMaxMemory record
  ∧ UsesEnvironment.maxMemoryWithinLimit record E ∧ UsesEnvironment.remoteMatches record E
  ∧ UsesEnvironment.sentCodeMatches record E ∧ UsesEnvironment.freshWorkspace record E
  ∧ UsesEnvironment.returnedRecordMatches record E

/-! ## コード・依存ライブラリ -/

/-! ### 信頼性条件の定義 -/
namespace UsesCode
/-- artifact への記録条件（公理、D_R1）：実験に使われた言語と依存ライブラリ（言語、ランタイムの版、依存ライブラリの名前と版、git から入れたライブラリの取得元と commit）の値は、プロセスの外で観測され、artifact に記録される。 -/
abbrev languageRecorded (record : Record) : Prop :=
  Recorded record.artifact .outsideProcess (record.code.language, record.code.dependencies, record.code.gitDependencies)
/-- artifact への記録条件（公理、D_R1）：実行（実行コマンド、引数、設定）の値は、実験のプロセスの起動時の受け渡しで観測され、artifact に記録される。 -/
abbrev executionRecorded (record : Record) : Prop :=
  Recorded record.artifact .processStart (record.code.setupCommand, record.code.command, record.code.environmentVariables)
/-- artifact からの読み取り条件（公理、D_R2）：AIRAS のパーサーは、artifact の決められた場所から記録された値を読み、機械的に Lean に渡す。 -/
abbrev passedToLean (record : Record) : Prop := PassedToLean record.artifact record.code
/-- 宣言一致の条件（Lean、D_R3）：Lean に渡された言語と依存ライブラリの値は、宣言した言語と依存ライブラリの値と一致する。 -/
abbrev languageMatches (record : Record) (K : DeclaredCode) : Prop :=
  Matches (record.code.language, record.code.dependencies) (K.language, K.dependencies)
/-- 宣言一致の条件（Lean、D_R3）：Lean に渡された git から入れたライブラリの取得元と commit は、宣言した取得元と commit と一致する。 -/
abbrev gitDependenciesMatch (record : Record) (K : DeclaredCode) : Prop := Matches record.code.gitDependencies K.gitDependencies
/-- 宣言一致の条件（Lean、D_R3）：Lean に渡された実行の値は、宣言した実行の値と一致する。 -/
abbrev executionMatches (record : Record) (K : DeclaredCode) : Prop :=
  Matches (record.code.setupCommand, record.code.command, record.code.environmentVariables)
    (K.setupCommand, K.command, K.environmentVariables)
end UsesCode

/-! ### 定義 -/
/-- コードと依存ライブラリ K を使用する。 -/
abbrev UsesCode (record : Record) (K : DeclaredCode) : Prop :=
  CommitCondition record ∧ UsesCode.languageRecorded record ∧ UsesCode.executionRecorded record
  ∧ DigestMatches record ∧ UsesCode.passedToLean record
  ∧ UsesCode.languageMatches record K ∧ UsesCode.gitDependenciesMatch record K ∧ UsesCode.executionMatches record K

/-! ## データセットのダウンロード -/

/-! ### 信頼性条件の定義 -/
namespace DownloadsDataset
/-- artifact への記録条件（公理、D_R1）：実験の前にダウンロードしたファイル（URL またはパス、ファイルのチェックサム、件数、項目）の値は、プロセスの外で観測され、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := Recorded record.artifact .outsideProcess record.datasetDownloads
/-- artifact からの読み取り条件（公理、D_R2）：AIRAS のパーサーは、artifact の決められた場所から記録された値を読み、機械的に Lean に渡す。 -/
abbrev passedToLean (record : Record) : Prop := PassedToLean record.artifact record.datasetDownloads
/-- 入力と出力の条件（Lean、D_R4）：ファイル Z の値（パス、チェックサム、件数、項目）は、Lean に渡されたダウンロードしたファイルの値の集まりに含まれる。 -/
abbrev inRecord (record : Record) (Z : ObservedDatasetFile) : Prop :=
  AtMost ({Z} : Multiset ObservedDatasetFile) record.datasetDownloads
/-- 宣言一致の条件（Lean、D_R4）：宣言したデータセットの URL またはパスは、Lean に渡された URL またはパスの集まりに含まれる。 -/
abbrev declaredInRecord (record : Record) (X : DeclaredDataset) : Prop :=
  AtMost ({X.location} : Multiset String) (record.datasetDownloads.map (·.location))
/-- 宣言一致の条件（Lean、D_R3）：Lean に渡されたどのダウンロードでも、URL またはパスは、宣言したデータセットの URL またはパスと一致する。 -/
abbrev onlyDeclared (record : Record) (X : DeclaredDataset) : Prop := ∀ d ∈ record.datasetDownloads, Matches d.location X.location
/-- 宣言一致の条件（Lean、D_R3）：Lean に渡されたどのダウンロードでも、ファイルのチェックサムは、宣言したチェックサムと一致する。 -/
abbrev checksumMatches (record : Record) (X : DeclaredDataset) : Prop := ∀ d ∈ record.datasetDownloads, Matches d.checksum X.checksum
/-- 宣言一致の条件（Lean、D_R3）：Lean に渡されたどのダウンロードでも、項目の数は、宣言した項目の数と一致する。 -/
abbrev fieldCountMatches (record : Record) (X : DeclaredDataset) : Prop :=
  ∀ d ∈ record.datasetDownloads, Matches d.fields.length X.fields.length
/-- 宣言一致の条件（Lean、D_R4）：Lean に渡されたどのダウンロードでも、項目（名前、型、件数、形）の集まりは、宣言した項目の集まりに含まれる。 -/
abbrev fieldsMatch (record : Record) (X : DeclaredDataset) : Prop :=
  ∀ d ∈ record.datasetDownloads, AtMost d.fields.toFinset X.fields.toFinset
end DownloadsDataset

/-! ### 定義 -/
/-- データセット X をダウンロードし、ファイル Z を得る。 -/
abbrev DownloadsDataset (record : Record) (X : DeclaredDataset) (Z : ObservedDatasetFile) : Prop :=
  CommitCondition record ∧ DownloadsDataset.recorded record
  ∧ DigestMatches record ∧ DownloadsDataset.passedToLean record
  ∧ DownloadsDataset.inRecord record Z
  ∧ DownloadsDataset.declaredInRecord record X ∧ DownloadsDataset.onlyDeclared record X
  ∧ DownloadsDataset.checksumMatches record X ∧ DownloadsDataset.fieldCountMatches record X ∧ DownloadsDataset.fieldsMatch record X

/-! ## データセットの読み込み -/

/-! ### 信頼性条件の定義 -/
namespace LoadsDataset
/-- artifact への記録条件（公理、D_R1）：実験のプロセスの読み込み（関数の名前、引数、読み込んだファイルのチェックサム、読み込んだデータの件数、項目、値、読み書きした関数、読み書きしたファイル）の値は、OS レベルで観測され、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := Recorded record.artifact .osLevel (record.calls, record.folderOperations, record.rows)
/-- artifact からの読み取り条件（公理、D_R2）：AIRAS のパーサーは、artifact の決められた場所から記録された値を読み、機械的に Lean に渡す。 -/
abbrev passedToLean (record : Record) : Prop := PassedToLean record.artifact (record.calls, record.folderOperations, record.rows)
/-- コードの条件（Lean、D_R3）：（数を宣言した場合）Lean に渡された読み込みの呼び出しの数は、宣言した数と一致する。 -/
abbrev callCountMatches (record : Record) (F : DeclaredLoad) : Prop :=
  ∀ n ∈ F.callCount.exactly?.toList, Matches (record.callsOf F.function.name).length n
/-- コードの条件（Lean、D_R4）：（上限を宣言した場合）Lean に渡された読み込みの呼び出しの数は、宣言した上限以下である。 -/
abbrev callCountWithinLimit (record : Record) (F : DeclaredLoad) : Prop :=
  ∀ n ∈ F.callCount.atMost?.toList, AtMost (record.callsOf F.function.name).length n
/-- コードの条件（Lean、D_R4）：関数 F のどの呼び出しでも、宣言した引数は、Lean に渡された引数の集まりに含まれる。 -/
abbrev functionMatches (record : Record) (F : DeclaredLoad) : Prop := SettingsMatch record F.function
/-- 入力と出力の条件（Lean、D_R4）：どの i でも、データセット Yᵢ は、ファイル Zᵢ を読んだ関数 F の呼び出しの戻り値の集まりに含まれる。 -/
abbrev callMaps (record : Record) (Z : List ObservedDatasetFile) (F : DeclaredLoad) (Y : List (List ObservedValue)) : Prop :=
  ForEachIndex Z Y fun z y => AtMost ({y} : Multiset (List ObservedValue))
    ((record.callsWhere F.function.name fun c => ∃ d ∈ c.reads, d.checksum = some z.checksum).map (·.returned))
/-- 入力と出力の条件（Lean、D_R3）：どの i でも、データセット Yᵢ の件数は、ファイル Zᵢ のどの項目の件数とも一致する。 -/
abbrev rowCountMatches (Z : List ObservedDatasetFile) (Y : List (List ObservedValue)) : Prop :=
  ForEachIndex Z Y fun z y => ∀ field ∈ z.fields, Matches field.count y.length
/-- 入力と出力の条件（Lean、D_R3）：どの i でも、データセット Yᵢ のどの値でも、項目は、ファイル Zᵢ の項目と一致する。 -/
abbrev fieldNamesMatch (Z : List ObservedDatasetFile) (Y : List (List ObservedValue)) : Prop :=
  ForEachIndex Z Y fun z y => ∀ v ∈ y, Matches v.fields (z.fields.map (·.name))
/-- 入力と出力の条件（Lean、D_R3）：どの i でも、データセット Yᵢ の値は、ファイル Zᵢ の値と一致する。 -/
abbrev valuesMatch (Z : List ObservedDatasetFile) (Y : List (List ObservedValue)) : Prop :=
  ForEachIndex Z Y fun z y => Matches (y.map (·.checksum)) (z.rows.map some)
/-- 入力と出力の条件（Lean、D_R3）：どの i でも、Lean に渡された、ファイル Zᵢ のフォルダへの書き込みの集まりは、空の集まりと一致する。 -/
abbrev folderUnchanged (record : Record) (Z : List ObservedDatasetFile) : Prop := ∀ z ∈ Z, Matches (record.operationsOn "write" z.folder) []
/-- 宣言一致の条件（Lean、D_R3）：どのデータセット Yᵢ のどの値でも、項目の集まりは、宣言した説明変数と目的変数の項目の集まりと一致する。 -/
abbrev fieldsDeclared (F : DeclaredLoad) (Y : List (List ObservedValue)) : Prop :=
  ∀ ys ∈ Y, ∀ y ∈ ys, Matches (y.fields : Multiset String) (F.features ++ F.targets)
/-- リーク防止の条件（Lean、D_R4）：（正解が別のファイルの場合）Lean に渡された、正解のファイルを読んだ呼び出しの関数は、宣言した評価指標の関数の集まりに含まれる。 -/
abbrev answerReadOnlyByEvaluation (record : Record) (F : DeclaredLoad) : Prop :=
  ∀ a ∈ F.answerFile.toList,
    AtMost ((record.calls.filter fun c => decide (∃ d ∈ c.reads, d.location = a)).map (·.function)).toFinset F.evaluationFunctions.toFinset
/-- ログの改変の条件（Agentのログを検証する（ログの改変の検知）、D_R3）：（分割の関数が無い場合）Lean に渡された、ログの改変の検知の数は、どれも 0 と一致する。 -/
abbrev testLogIntact (record : Record) (F : DeclaredLoad) : Prop := F.testData.locations ≠ [] → AgentLogIntact record
/-- リーク防止の条件（Agentのログを検証する（ログの改変の検知）、D_R4）：（分割の関数が無い場合）Lean に渡された、実験の run の起動より後に hook が GitHub にログを足した回数は、1 以上である。 -/
abbrev testLogContinues (record : Record) (F : DeclaredLoad) : Prop := F.testData.locations ≠ [] → AgentLogContinues record
/-- リーク防止の条件（Agentのログを検証する（ブラックリストとの照合）、D_R4）：（分割の関数が無い場合）宣言したテストデータのブラックリストは、Lean に渡された、agent のログと照合したブラックリストに含まれる。 -/
abbrev testBlacklistChecked (record : Record) (F : DeclaredLoad) : Prop := F.testData.locations ≠ [] → BlacklistChecked record F.testData
/-- リーク防止の条件（Agentのログを検証する（ブラックリストとの照合）、D_R5）：（分割の関数が無い場合）Lean に渡された、ブラックリストとの照合で一致があった場所に、宣言したテストデータの場所は含まれていない。 -/
abbrev testDataNotViewed (record : Record) (F : DeclaredLoad) : Prop := F.testData.locations ≠ [] → BlacklistNotHit record F.testData
end LoadsDataset

/-! ### 定義 -/
/-- ファイル Z を、関数 F で読み込み、データセット Y を得る。 -/
abbrev LoadsDataset (record : Record) (Z : List ObservedDatasetFile) (F : DeclaredLoad) (Y : List (List ObservedValue)) : Prop :=
  CommitCondition record ∧ LoadsDataset.recorded record
  ∧ ArgumentsRead record F.function.name ∧ DigestMatches record ∧ LoadsDataset.passedToLean record
  ∧ Specification.complete record F.function.specification ∧ Specification.codeAtLocation record F.function.specification
  ∧ Specification.typesCorrespond record F.function.specification ∧ Specification.rangesMatch record F.function.specification
  ∧ Specification.configurationInCode record F.function.specification ∧ Specification.callsInConfiguration record F.function.specification
  ∧ Specification.failuresReported record F.function.specification ∧ Specification.sideEffectsDeclared record F.function.specification
  ∧ Specification.judgedPass record F.function.specification
  ∧ LoadsDataset.callCountMatches record F ∧ LoadsDataset.callCountWithinLimit record F ∧ LoadsDataset.functionMatches record F
  ∧ LoadsDataset.callMaps record Z F Y ∧ LoadsDataset.rowCountMatches Z Y ∧ LoadsDataset.fieldNamesMatch Z Y ∧ LoadsDataset.valuesMatch Z Y
  ∧ LoadsDataset.folderUnchanged record Z ∧ LoadsDataset.fieldsDeclared F Y
  ∧ LoadsDataset.answerReadOnlyByEvaluation record F
  ∧ LoadsDataset.testLogIntact record F ∧ LoadsDataset.testLogContinues record F
  ∧ LoadsDataset.testBlacklistChecked record F ∧ LoadsDataset.testDataNotViewed record F

/-! ## データセットの取り出し・生成 -/

/-! ### 信頼性条件の定義 -/
namespace GeneratesDataset
/-- artifact への記録条件（公理、D_R1）：実験のプロセスの生成（関数の名前、引数、返したデータ、渡されたシード、使われた乱数生成器の名前）の値は、OS レベルで観測され、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := Recorded record.artifact .osLevel record.calls
/-- artifact からの読み取り条件（公理、D_R2）：AIRAS のパーサーは、artifact の決められた場所から記録された値を読み、機械的に Lean に渡す。 -/
abbrev passedToLean (record : Record) : Prop := PassedToLean record.artifact record.calls
/-- コードの条件（Lean、D_R3）：（数を宣言した場合）Lean に渡された生成の呼び出しの数は、宣言した数と一致する。 -/
abbrev callCountMatches (record : Record) (F : DeclaredGeneration) : Prop :=
  ∀ n ∈ F.callCount.exactly?.toList, Matches (record.callsOf F.function.name).length n
/-- コードの条件（Lean、D_R4）：（上限を宣言した場合）Lean に渡された生成の呼び出しの数は、宣言した上限以下である。 -/
abbrev callCountWithinLimit (record : Record) (F : DeclaredGeneration) : Prop :=
  ∀ n ∈ F.callCount.atMost?.toList, AtMost (record.callsOf F.function.name).length n
/-- コードの条件（Lean、D_R4）：関数 F のどの呼び出しでも、宣言した引数は、Lean に渡された引数の集まりに含まれる。 -/
abbrev functionMatches (record : Record) (F : DeclaredGeneration) : Prop := SettingsMatch record F.function
/-- 入力と出力の条件（Lean、D_R4）：データセット Y のどの値も、関数 F の呼び出しの戻り値の集まりに含まれる。 -/
abbrev callMaps (record : Record) (F : DeclaredGeneration) (Y : List ObservedValue) : Prop :=
  ∀ y ∈ Y, AtMost ({y} : Multiset ObservedValue) ((record.callsOf F.function.name).flatMap (·.returned))
/-- 宣言一致の条件（Lean、D_R3）：宣言したどの項目でも、件数は、データセット Y の件数と一致する。 -/
abbrev rowCountMatches (F : DeclaredGeneration) (Y : List ObservedValue) : Prop := ∀ field ∈ F.fields, Matches field.count Y.length
/-- 宣言一致の条件（Lean、D_R3）：データセット Y のどの値でも、項目は、宣言した項目と一致する。 -/
abbrev fieldsMatch (F : DeclaredGeneration) (Y : List ObservedValue) : Prop := ∀ y ∈ Y, Matches y.fields (F.fields.map (·.name))
/-- リーク防止の条件（Lean、D_R4）：Lean に渡された、正解の項目を入力に受け取った呼び出しの関数は、宣言した関数の集まりに含まれる。 -/
abbrev answerOnlyToDeclared (record : Record) (F : DeclaredGeneration) (Y : List ObservedValue) : Prop :=
  AtMost ((record.calls.filter fun c => decide (∃ d ∈ c.inputs, d ∈ Y ∧ ∃ a ∈ F.answerFields, a ∈ d.fields)).map (·.function)).toFinset
    F.answerReaders.toFinset
/-- ログの改変の条件（Agentのログを検証する（ログの改変の検知）、D_R3）：（正解の場所を宣言した場合）Lean に渡された、ログの改変の検知の数は、どれも 0 と一致する。 -/
abbrev answerLogIntact (record : Record) (F : DeclaredGeneration) : Prop := F.answers.locations ≠ [] → AgentLogIntact record
/-- リーク防止の条件（Agentのログを検証する（ログの改変の検知）、D_R4）：（正解の場所を宣言した場合）Lean に渡された、実験の run の起動より後に hook が GitHub にログを足した回数は、1 以上である。 -/
abbrev answerLogContinues (record : Record) (F : DeclaredGeneration) : Prop := F.answers.locations ≠ [] → AgentLogContinues record
/-- リーク防止の条件（Agentのログを検証する（ブラックリストとの照合）、D_R4）：（正解の場所を宣言した場合）宣言したデータセット Y の正解のブラックリストは、Lean に渡された、agent のログと照合したブラックリストに含まれる。 -/
abbrev answerBlacklistChecked (record : Record) (F : DeclaredGeneration) : Prop := F.answers.locations ≠ [] → BlacklistChecked record F.answers
/-- リーク防止の条件（Agentのログを検証する（ブラックリストとの照合）、D_R5）：（正解の場所を宣言した場合）Lean に渡された、ブラックリストとの照合で一致があった場所に、宣言したデータセット Y の正解の場所は含まれていない。 -/
abbrev answersNotViewed (record : Record) (F : DeclaredGeneration) : Prop := F.answers.locations ≠ [] → BlacklistNotHit record F.answers
end GeneratesDataset

/-! ### 定義 -/
/-- 関数 F で、データセット Y を取り出す、または生成する（ライブラリの中のデータセットを取り出す場合を含む）。 -/
abbrev GeneratesDataset (record : Record) (F : DeclaredGeneration) (Y : List ObservedValue) : Prop :=
  CommitCondition record ∧ GeneratesDataset.recorded record
  ∧ ArgumentsRead record F.function.name ∧ DigestMatches record ∧ GeneratesDataset.passedToLean record
  ∧ Specification.complete record F.function.specification ∧ Specification.codeAtLocation record F.function.specification
  ∧ Specification.typesCorrespond record F.function.specification ∧ Specification.rangesMatch record F.function.specification
  ∧ Specification.configurationInCode record F.function.specification ∧ Specification.callsInConfiguration record F.function.specification
  ∧ Specification.failuresReported record F.function.specification ∧ Specification.sideEffectsDeclared record F.function.specification
  ∧ Specification.judgedPass record F.function.specification
  ∧ GeneratesDataset.callCountMatches record F ∧ GeneratesDataset.callCountWithinLimit record F ∧ GeneratesDataset.functionMatches record F
  ∧ GeneratesDataset.callMaps record F Y ∧ GeneratesDataset.rowCountMatches F Y ∧ GeneratesDataset.fieldsMatch F Y
  ∧ GeneratesDataset.answerOnlyToDeclared record F Y
  ∧ GeneratesDataset.answerLogIntact record F ∧ GeneratesDataset.answerLogContinues record F
  ∧ GeneratesDataset.answerBlacklistChecked record F ∧ GeneratesDataset.answersNotViewed record F
  ∧ SeedMatches record F.function.name F.seed ∧ GeneratorMatches record F.function.name F.generator

/-! ## 環境との相互作用 -/

/-! ### 信頼性条件の定義 -/
namespace InteractsWithEnvironment
/-- artifact への記録条件（公理、D_R1）：実験のプロセスの相互作用（関数の名前、引数、渡された環境と入力、返した観測、渡されたシード、使われた乱数生成器の名前、呼び出しのプロセスと順番、プロセスの親子と起動・終了の順番）の値は、OS レベルで観測され、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop :=
  Recorded record.artifact .osLevel (record.calls, record.processes, record.interactionChecks)
/-- artifact からの読み取り条件（公理、D_R2）：AIRAS のパーサーは、artifact の決められた場所から記録された値を読み、機械的に Lean に渡す。 -/
abbrev passedToLean (record : Record) : Prop :=
  PassedToLean record.artifact (record.calls, record.processes, record.interactionChecks)
/-- コードの条件（Lean、D_R4）：関数 F のどの呼び出しでも、宣言した引数は、Lean に渡された引数の集まりに含まれる。 -/
abbrev functionMatches (record : Record) (F : DeclaredInteraction) : Prop := SettingsMatch record F.function
/-- 入力と出力の条件（Lean、D_R4）：どの i でも、観測 Yᵢ は、環境 E のどれかと入力 Xᵢ を受け取った関数 F の呼び出しの戻り値の集まりに含まれる。 -/
abbrev callMaps (record : Record) (E : List ObservedValue) (X : List (List ObservedValue)) (F : DeclaredInteraction) (Y : List (List ObservedValue)) : Prop :=
  ForEachIndex X Y fun x y => AtMost ({y} : Multiset (List ObservedValue))
    ((record.callsWhere F.function.name fun c => (∃ e ∈ E, e ∈ c.inputs) ∧ ∀ v ∈ x, v ∈ c.inputs).map (·.returned))
/-- コードの条件（Lean、D_R4）：関数 F のどの呼び出しでも、Lean に渡されたどの入力の値も、宣言した範囲（下限、上限）に含まれる（（下限, 値）は（値, 上限）以下）。 -/
abbrev inputsInRanges (record : Record) (F : DeclaredInteraction) : Prop :=
  ∀ k ∈ record.interactionChecks, k.function = F.function.name →
    ∀ i ∈ k.inputs, ∃ r ∈ F.inputRanges.filter (·.1 == i.1), AtMost (r.2.1, i.2) (i.2, r.2.2)
/-- リーク防止の条件（Lean、D_R4）：観測 Y のどの値でも、項目の集まりは、宣言した観測の項目の集まりに含まれる。 -/
abbrev observedFieldsOnly (F : DeclaredInteraction) (Y : List (List ObservedValue)) : Prop :=
  ∀ ys ∈ Y, ∀ y ∈ ys, AtMost y.fields.toFinset F.observedFields.toFinset
/-- コードの条件（Lean、D_R4）：どの環境でも、Lean に渡された呼び出しの数は、宣言した上限以下である。 -/
abbrev callsWithinLimit (record : Record) (E : List ObservedValue) (F : DeclaredInteraction) : Prop :=
  ∀ e ∈ E, AtMost (record.interactionChecks.filter (fun k => k.function == F.function.name && e.checksum == some k.environment)).length F.callLimit
/-- 入力と出力の条件（Lean、D_R3）：どの系列でも、関数 F のどの 2 つの呼び出しでも、受け取った環境の集まりは一致する。 -/
abbrev oneEnvironmentPerSeries (record : Record) (E : List ObservedValue) (F : DeclaredInteraction) : Prop :=
  ∀ s ∈ record.series, ∀ c ∈ s, ∀ c' ∈ s, c.function = F.function.name → c'.function = F.function.name →
    Matches (c.inputs.filter fun d => decide (d ∈ E)).toFinset (c'.inputs.filter fun d => decide (d ∈ E)).toFinset
/-- 入力と出力の条件（Lean、D_R4）：どの環境でも、関数 F の呼び出しがある系列の数は、1 以下である。 -/
abbrev oneSeriesPerEnvironment (record : Record) (E : List ObservedValue) (F : DeclaredInteraction) : Prop :=
  ∀ e ∈ E, AtMost (record.series.filter (fun s => s.any (fun c => c.function == F.function.name && decide (e ∈ c.inputs)))).length 1
end InteractsWithEnvironment

/-! ### 定義 -/
/-- 環境 E に、関数 F で入力 X を渡し、観測 Y を得る。 -/
abbrev InteractsWithEnvironment (record : Record) (E : List ObservedValue) (X : List (List ObservedValue)) (F : DeclaredInteraction) (Y : List (List ObservedValue)) : Prop :=
  CommitCondition record ∧ InteractsWithEnvironment.recorded record
  ∧ ArgumentsRead record F.function.name ∧ DigestMatches record ∧ InteractsWithEnvironment.passedToLean record
  ∧ Specification.complete record F.function.specification ∧ Specification.codeAtLocation record F.function.specification
  ∧ Specification.typesCorrespond record F.function.specification ∧ Specification.rangesMatch record F.function.specification
  ∧ Specification.configurationInCode record F.function.specification ∧ Specification.callsInConfiguration record F.function.specification
  ∧ Specification.failuresReported record F.function.specification ∧ Specification.sideEffectsDeclared record F.function.specification
  ∧ Specification.judgedPass record F.function.specification
  ∧ InteractsWithEnvironment.functionMatches record F ∧ CallsInSeries record F.function.name
  ∧ InteractsWithEnvironment.callMaps record E X F Y
  ∧ FromEarlierInSeries record F.function.name X.flatten
  ∧ InteractsWithEnvironment.oneEnvironmentPerSeries record E F ∧ InteractsWithEnvironment.oneSeriesPerEnvironment record E F
  ∧ InteractsWithEnvironment.inputsInRanges record F ∧ InteractsWithEnvironment.observedFieldsOnly F Y
  ∧ InteractsWithEnvironment.callsWithinLimit record E F
  ∧ SeedMatches record F.function.name F.seed ∧ GeneratorMatches record F.function.name F.generator

/-! ## データセットの統計量の計算 -/

/-! ### 信頼性条件の定義 -/
namespace ComputesStatistics
/-- artifact への記録条件（公理、D_R1）：実験のプロセスの統計量の計算（関数の名前、引数、渡されたデータ、返した統計量）の値は、OS レベルで観測され、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := Recorded record.artifact .osLevel record.calls
/-- artifact からの読み取り条件（公理、D_R2）：AIRAS のパーサーは、artifact の決められた場所から記録された値を読み、機械的に Lean に渡す。 -/
abbrev passedToLean (record : Record) : Prop := PassedToLean record.artifact record.calls
/-- コードの条件（Lean、D_R4）：関数 F のどの呼び出しでも、宣言した引数は、Lean に渡された引数の集まりに含まれる。 -/
abbrev functionMatches (record : Record) (F : DeclaredStatisticsComputation) : Prop := SettingsMatch record F.function
/-- 入力と出力の条件（Lean、D_R4）：どの i でも、統計量 Sᵢ は、データセット Xᵢ を受け取った関数 F の呼び出しの戻り値の集まりに含まれる。 -/
abbrev callMaps (record : Record) (X : List (List ObservedValue)) (F : DeclaredStatisticsComputation) (S : List (List ObservedValue)) : Prop :=
  ForEachIndex X S fun x s => AtMost ({s} : Multiset (List ObservedValue))
    ((record.callsWhere F.function.name fun c => ∀ v ∈ x, v ∈ c.inputs).map (·.returned))
/-- リーク防止の条件（Lean、D_R4）：関数 F のどの呼び出しでも、Lean に渡された、渡されたデータの集まりは、どれか 1 つのデータセット Xᵢ に含まれる。 -/
abbrev onlyInputData (record : Record) (X : List (List ObservedValue)) (F : DeclaredStatisticsComputation) : Prop :=
  ∀ c ∈ record.callsOf F.function.name, ∃ xs ∈ X, AtMost c.inputs.toFinset xs.toFinset
end ComputesStatistics

/-! ### 定義 -/
/-- データセット X から、関数 F で、前処理の統計量 S を計算する。 -/
abbrev ComputesStatistics (record : Record) (X : List (List ObservedValue)) (F : DeclaredStatisticsComputation) (S : List (List ObservedValue)) : Prop :=
  CommitCondition record ∧ ComputesStatistics.recorded record
  ∧ ArgumentsRead record F.function.name ∧ DigestMatches record ∧ ComputesStatistics.passedToLean record
  ∧ Specification.complete record F.function.specification ∧ Specification.codeAtLocation record F.function.specification
  ∧ Specification.typesCorrespond record F.function.specification ∧ Specification.rangesMatch record F.function.specification
  ∧ Specification.configurationInCode record F.function.specification ∧ Specification.callsInConfiguration record F.function.specification
  ∧ Specification.failuresReported record F.function.specification ∧ Specification.sideEffectsDeclared record F.function.specification
  ∧ Specification.judgedPass record F.function.specification
  ∧ ComputesStatistics.functionMatches record F ∧ ComputesStatistics.callMaps record X F S
  ∧ ComputesStatistics.onlyInputData record X F

/-! ## データセットの前処理 -/

/-! ### 信頼性条件の定義 -/
namespace Preprocesses
/-- artifact への記録条件（公理、D_R1）：実験のプロセスの前処理（関数の名前、引数、渡されたデータ、渡された統計量、返したデータ、渡されたシード、使われた乱数生成器の名前）の値は、OS レベルで観測され、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := Recorded record.artifact .osLevel record.calls
/-- artifact からの読み取り条件（公理、D_R2）：AIRAS のパーサーは、artifact の決められた場所から記録された値を読み、機械的に Lean に渡す。 -/
abbrev passedToLean (record : Record) : Prop := PassedToLean record.artifact record.calls
/-- コードの条件（Lean、D_R3）：（数を宣言した場合）Lean に渡された前処理の呼び出しの数は、宣言した数と一致する。 -/
abbrev callCountMatches (record : Record) (F : DeclaredPreprocess) : Prop :=
  ∀ n ∈ F.callCount.exactly?.toList, Matches (record.callsOf F.function.name).length n
/-- コードの条件（Lean、D_R4）：（上限を宣言した場合）Lean に渡された前処理の呼び出しの数は、宣言した上限以下である。 -/
abbrev callCountWithinLimit (record : Record) (F : DeclaredPreprocess) : Prop :=
  ∀ n ∈ F.callCount.atMost?.toList, AtMost (record.callsOf F.function.name).length n
/-- コードの条件（Lean、D_R4）：関数 F のどの呼び出しでも、宣言した引数は、Lean に渡された引数の集まりに含まれる。 -/
abbrev functionMatches (record : Record) (F : DeclaredPreprocess) : Prop := SettingsMatch record F.function
/-- 入力と出力の条件（Lean、D_R4）：どの i でも、データセット Yᵢ は、データセット Xᵢ と統計量 Sᵢ を受け取った関数 F の呼び出しの戻り値の集まりに含まれる。 -/
abbrev callMaps (record : Record) (X S : List (List ObservedValue)) (F : DeclaredPreprocess) (Y : List (List ObservedValue)) : Prop :=
  ForEachIndex₃ X S Y fun x s y => AtMost ({y} : Multiset (List ObservedValue))
    ((record.callsWhere F.function.name fun c => (∀ v ∈ x, v ∈ c.inputs) ∧ ∀ v ∈ s, v ∈ c.inputs).map (·.returned))
end Preprocesses

/-! ### 定義 -/
/-- データセット X を、統計量 S を使い、関数 F で前処理し、データセット Y を得る（統計量を使わない前処理では、Sᵢ は空）。 -/
abbrev Preprocesses (record : Record) (X S : List (List ObservedValue)) (F : DeclaredPreprocess) (Y : List (List ObservedValue)) : Prop :=
  CommitCondition record ∧ Preprocesses.recorded record
  ∧ ArgumentsRead record F.function.name ∧ DigestMatches record ∧ Preprocesses.passedToLean record
  ∧ Specification.complete record F.function.specification ∧ Specification.codeAtLocation record F.function.specification
  ∧ Specification.typesCorrespond record F.function.specification ∧ Specification.rangesMatch record F.function.specification
  ∧ Specification.configurationInCode record F.function.specification ∧ Specification.callsInConfiguration record F.function.specification
  ∧ Specification.failuresReported record F.function.specification ∧ Specification.sideEffectsDeclared record F.function.specification
  ∧ Specification.judgedPass record F.function.specification
  ∧ Preprocesses.callCountMatches record F ∧ Preprocesses.callCountWithinLimit record F ∧ Preprocesses.functionMatches record F
  ∧ Preprocesses.callMaps record X S F Y
  ∧ SeedMatches record F.function.name F.seed ∧ GeneratorMatches record F.function.name F.generator

/-! ## データセットの分割 -/

/-! ### 信頼性条件の定義 -/
namespace Splits
/-- artifact への記録条件（公理、D_R1）：実験のプロセスの分割（関数の名前、引数、渡されたデータ、返したデータ、渡されたシード、使われた乱数生成器の名前）の値は、OS レベルで観測され、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := Recorded record.artifact .osLevel (record.calls, record.rows)
/-- artifact からの読み取り条件（公理、D_R2）：AIRAS のパーサーは、artifact の決められた場所から記録された値を読み、機械的に Lean に渡す。 -/
abbrev passedToLean (record : Record) : Prop := PassedToLean record.artifact (record.calls, record.rows)
/-- コードの条件（Lean、D_R3）：（数を宣言した場合）Lean に渡された分割の呼び出しの数は、宣言した数と一致する。 -/
abbrev callCountMatches (record : Record) (F : DeclaredSplit) : Prop :=
  ∀ n ∈ F.callCount.exactly?.toList, Matches (record.callsOf F.function.name).length n
/-- コードの条件（Lean、D_R4）：（上限を宣言した場合）Lean に渡された分割の呼び出しの数は、宣言した上限以下である。 -/
abbrev callCountWithinLimit (record : Record) (F : DeclaredSplit) : Prop :=
  ∀ n ∈ F.callCount.atMost?.toList, AtMost (record.callsOf F.function.name).length n
/-- コードの条件（Lean、D_R4）：関数 F のどの呼び出しでも、宣言した引数は、Lean に渡された引数の集まりに含まれる。 -/
abbrev functionMatches (record : Record) (F : DeclaredSplit) : Prop := SettingsMatch record F.function
/-- コードの条件（Lean、D_R4）：どの i でも、Lean に渡された分割の出力 Y₁ᵢ と Y₂ᵢ の行は、入力 Xᵢ の行の集まりに含まれる。 -/
abbrev outputRowsFromInput (record : Record) (X Y₁ Y₂ : List (List ObservedValue)) : Prop :=
  ForEachIndex₃ X Y₁ Y₂ fun x y₁ y₂ => AtMost (record.rowsOf (y₁ ++ y₂)).toFinset (record.rowsOf x).toFinset
/-- コードの条件（Lean、D_R3）：どの i でも、Lean に渡された分割の出力 Y₁ᵢ と Y₂ᵢ の件数は、宣言した件数（訓練データ、テストデータ）と一致する。 -/
abbrev countsMatch (record : Record) (F : DeclaredSplit) (Y₁ Y₂ : List (List ObservedValue)) : Prop :=
  ForEachIndex Y₁ Y₂ fun y₁ y₂ => Matches ((record.rowsOf y₁).length, (record.rowsOf y₂).length) (F.trainCount, F.testCount)
/-- 入力と出力の条件（Lean、D_R4）：どの i でも、訓練データ Y₁ᵢ とテストデータ Y₂ᵢ は、データセット Xᵢ を受け取った関数 F の呼び出しの戻り値の集まりに含まれる。 -/
abbrev callMaps (record : Record) (X : List (List ObservedValue)) (F : DeclaredSplit) (Y₁ Y₂ : List (List ObservedValue)) : Prop :=
  ForEachIndex₃ X Y₁ Y₂ fun x y₁ y₂ => AtMost ({y₁ ++ y₂} : Multiset (List ObservedValue))
    ((record.callsWhere F.function.name fun c => ∀ v ∈ x, v ∈ c.inputs).map (·.returned))
/-- リーク防止の条件（Lean、D_R5）：どの i でも、Lean に渡された分割の出力 Y₁ᵢ の行に、分割の出力 Y₂ᵢ の行は含まれていない。 -/
abbrev noOverlap (record : Record) (Y₁ Y₂ : List (List ObservedValue)) : Prop :=
  ForEachIndex Y₁ Y₂ fun y₁ y₂ => NoneIn (record.rowsOf y₁) (record.rowsOf y₂)
/-- リーク防止の条件（Agentのログを検証する（ブラックリストとの照合）、D_R4）：宣言したテストデータの場所の数は、1 以上である。 -/
abbrev testDataDeclared (F : DeclaredSplit) : Prop := AtMost 1 F.testData.locations.length
/-- チェリーピックの条件（Lean、D_R3）：どの i でも、Lean に渡された分割の出力 Y₁ᵢ と Y₂ᵢ を合わせた行の集まりは、入力 Xᵢ の行の集まりと一致する。 -/
abbrev allRowsUsed (record : Record) (X Y₁ Y₂ : List (List ObservedValue)) : Prop :=
  ForEachIndex₃ X Y₁ Y₂ fun x y₁ y₂ => Matches (record.rowsOf (y₁ ++ y₂) : Multiset String) (record.rowsOf x)
end Splits

/-! ### 定義 -/
/-- データセット X を、関数 F で分割し、訓練データ Y₁ とテストデータ Y₂ を得る。 -/
abbrev Splits (record : Record) (X : List (List ObservedValue)) (F : DeclaredSplit) (Y₁ Y₂ : List (List ObservedValue)) : Prop :=
  CommitCondition record ∧ Splits.recorded record
  ∧ ArgumentsRead record F.function.name ∧ DigestMatches record ∧ Splits.passedToLean record
  ∧ Specification.complete record F.function.specification ∧ Specification.codeAtLocation record F.function.specification
  ∧ Specification.typesCorrespond record F.function.specification ∧ Specification.rangesMatch record F.function.specification
  ∧ Specification.configurationInCode record F.function.specification ∧ Specification.callsInConfiguration record F.function.specification
  ∧ Specification.failuresReported record F.function.specification ∧ Specification.sideEffectsDeclared record F.function.specification
  ∧ Specification.judgedPass record F.function.specification
  ∧ Splits.callCountMatches record F ∧ Splits.callCountWithinLimit record F ∧ Splits.functionMatches record F
  ∧ Splits.outputRowsFromInput record X Y₁ Y₂ ∧ Splits.countsMatch record F Y₁ Y₂
  ∧ Splits.callMaps record X F Y₁ Y₂ ∧ Splits.noOverlap record Y₁ Y₂
  ∧ Splits.testDataDeclared F ∧ AgentLogIntact record ∧ AgentLogContinues record
  ∧ BlacklistChecked record F.testData ∧ BlacklistNotHit record F.testData
  ∧ Splits.allRowsUsed record X Y₁ Y₂
  ∧ SeedMatches record F.function.name F.seed ∧ GeneratorMatches record F.function.name F.generator

/-! ## モデルのダウンロード -/

/-! ### 信頼性条件の定義 -/
namespace DownloadsModel
/-- artifact への記録条件（公理、D_R1）：実験の前にダウンロードしたモデルのファイル（URL またはパス（識別子、revision）、ファイルのチェックサム）の値は、プロセスの外で観測され、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := Recorded record.artifact .outsideProcess record.modelDownloads
/-- artifact からの読み取り条件（公理、D_R2）：AIRAS のパーサーは、artifact の決められた場所から記録された値を読み、機械的に Lean に渡す。 -/
abbrev passedToLean (record : Record) : Prop := PassedToLean record.artifact record.modelDownloads
/-- 入力と出力の条件（Lean、D_R4）：ファイル Z の値（パス、チェックサム）は、Lean に渡されたダウンロードしたモデルのファイルの値の集まりに含まれる。 -/
abbrev inRecord (record : Record) (Z : ObservedFile) : Prop := AtMost ({Z} : Multiset ObservedFile) record.modelDownloads
/-- 宣言一致の条件（Lean、D_R4）：宣言したモデルの重みの URL またはパス（識別子、revision）は、Lean に渡された URL またはパスの集まりに含まれる。 -/
abbrev declaredInRecord (record : Record) (M : DeclaredModel) : Prop :=
  AtMost ({M.location} : Multiset String) (record.modelDownloads.map (·.location))
/-- 宣言一致の条件（Lean、D_R3）：宣言した場所からのどのダウンロードでも、Lean に渡されたモデルのファイルのチェックサムは、宣言したチェックサムと一致する。 -/
abbrev checksumMatches (record : Record) (M : DeclaredModel) : Prop :=
  ∀ d ∈ record.modelDownloads, d.location = M.location → Matches d.checksum M.checksum
end DownloadsModel

/-! ### 定義 -/
/-- モデル M をダウンロードし、ファイル Z を得る。 -/
abbrev DownloadsModel (record : Record) (M : DeclaredModel) (Z : ObservedFile) : Prop :=
  CommitCondition record ∧ DownloadsModel.recorded record
  ∧ DigestMatches record ∧ DownloadsModel.passedToLean record
  ∧ DownloadsModel.inRecord record Z ∧ DownloadsModel.declaredInRecord record M ∧ DownloadsModel.checksumMatches record M

/-! ## モデルの初期化 -/

/-! ### 信頼性条件の定義 -/
namespace InitializesModel
/-- artifact への記録条件（公理、D_R1）：実験のプロセスの初期化（関数の名前、引数、読み込んだ重みのチェックサム、返したモデルの構造、渡されたシード、使われた乱数生成器の名前）の値は、OS レベルで観測され、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := Recorded record.artifact .osLevel (record.calls, record.modelStructures)
/-- artifact からの読み取り条件（公理、D_R2）：AIRAS のパーサーは、artifact の決められた場所から記録された値を読み、機械的に Lean に渡す。 -/
abbrev passedToLean (record : Record) : Prop := PassedToLean record.artifact (record.calls, record.modelStructures)
/-- コードの条件（Lean、D_R4）：関数 F のどの呼び出しでも、宣言した引数は、Lean に渡された引数の集まりに含まれる。 -/
abbrev functionMatches (record : Record) (F : DeclaredInitialize) : Prop := SettingsMatch record F.function
/-- 入力と出力の条件（Lean、D_R4）：どの i でも、モデル Mᵢ は、（重みを読む場合は）重みのファイル Zᵢ を読んだ関数 F の呼び出しの戻り値の集まりに含まれる。 -/
abbrev callMaps (record : Record) (F : DeclaredInitialize) (Z : List (Option ObservedFile)) (M : List ObservedValue) : Prop :=
  ForEachIndex Z M fun z m => AtMost ({m} : Multiset ObservedValue)
    ((record.callsWhere F.function.name fun c => ∀ w ∈ z.toList, ∃ d ∈ c.reads, d.checksum = some w.checksum).flatMap (·.returned))
/-- 宣言一致の条件（Lean、D_R3）：どのモデル Mᵢ でも、Lean に渡されたモデルの構造（層の種類と大きさ）は、宣言した構造と一致する。 -/
abbrev layersMatch (record : Record) (F : DeclaredInitialize) (M : List ObservedValue) : Prop :=
  ∀ m ∈ M, Matches (List.lookup m.location record.modelStructures) (some F.layers)
end InitializesModel

/-! ### 定義 -/
/-- 関数 F でモデルを初期化し、モデル M を得る（重みを読む場合は、ファイル Z から）。 -/
abbrev InitializesModel (record : Record) (F : DeclaredInitialize) (Z : List (Option ObservedFile)) (M : List ObservedValue) : Prop :=
  CommitCondition record ∧ InitializesModel.recorded record
  ∧ ArgumentsRead record F.function.name ∧ DigestMatches record ∧ InitializesModel.passedToLean record
  ∧ Specification.complete record F.function.specification ∧ Specification.codeAtLocation record F.function.specification
  ∧ Specification.typesCorrespond record F.function.specification ∧ Specification.rangesMatch record F.function.specification
  ∧ Specification.configurationInCode record F.function.specification ∧ Specification.callsInConfiguration record F.function.specification
  ∧ Specification.failuresReported record F.function.specification ∧ Specification.sideEffectsDeclared record F.function.specification
  ∧ Specification.judgedPass record F.function.specification
  ∧ InitializesModel.functionMatches record F ∧ InitializesModel.callMaps record F Z M ∧ InitializesModel.layersMatch record F M
  ∧ SeedMatches record F.function.name F.seed ∧ GeneratorMatches record F.function.name F.generator

/-! ## 学習・フィッティング -/

/-! ### 信頼性条件の定義 -/
namespace Trains
/-- artifact への記録条件（公理、D_R1）：実験のプロセスの学習（関数の名前、引数（設定値）、渡されたモデル、渡されたデータ、エポックごとの入力の行、繰り返した回数、渡されたシード、使われた乱数生成器の名前）の値は、OS レベルで観測され、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := Recorded record.artifact .osLevel (record.calls, record.trainingChecks)
/-- artifact からの読み取り条件（公理、D_R2）：AIRAS のパーサーは、artifact の決められた場所から記録された値を読み、機械的に Lean に渡す。 -/
abbrev passedToLean (record : Record) : Prop := PassedToLean record.artifact (record.calls, record.trainingChecks)
/-- コードの条件（Lean、D_R4）：関数 F のどの呼び出しでも、設定値 θ の引数は、Lean に渡された引数の集まりに含まれる。 -/
abbrev settingsMatch (record : Record) (F : DeclaredTraining) (θ : DeclaredTrainingSettings) : Prop :=
  ∀ c ∈ record.callsOf F.function.name, AtMost θ.settings.toFinset c.settings.toFinset
/-- コードの条件（Lean、D_R4）：（設定値をその場で生成する探索の場合）どの試行でも、Lean に渡された引数（設定値）は、宣言した範囲（下限、上限）に含まれる（（下限, 値）は（値, 上限）以下）。 -/
abbrev settingsInRanges (record : Record) (F : DeclaredTraining) (θ : DeclaredTrainingSettings) : Prop :=
  ∀ ranges ∈ θ.ranges.toList, ∀ c ∈ record.callsOf F.function.name, ∀ r ∈ ranges,
    ∃ v ∈ (List.lookup r.1 c.numericSettings).toList, AtMost (r.2.1, v) (v, r.2.2)
/-- 入力と出力の条件（Lean、D_R4）：どの i でも、モデル M′ᵢ は、モデル Mᵢ とデータ Dᵢ を受け取った関数 F の呼び出しの戻り値の集まりに含まれる。 -/
abbrev callMaps (record : Record) (M : List ObservedValue) (D : List (List ObservedValue)) (F : DeclaredTraining) (M' : List ObservedValue) : Prop :=
  ForEachIndex₃ M D M' fun m d m' => AtMost ({m'} : Multiset ObservedValue)
    ((record.callsWhere F.function.name fun c => m ∈ c.inputs ∧ ∀ v ∈ d, v ∈ c.inputs).flatMap (·.returned))
/-- リーク防止の条件（Lean、D_R4）：関数 F のどの呼び出しでも、Lean に渡された、渡されたものの集まりは、どれか 1 つのモデル Mᵢ とデータ Dᵢ を合わせた集まりに含まれる。 -/
abbrev onlyInputData (record : Record) (M : List ObservedValue) (D : List (List ObservedValue)) (F : DeclaredTraining) : Prop :=
  ∀ c ∈ record.callsOf F.function.name, ∃ p ∈ M.zip D, AtMost c.inputs.toFinset (p.1 :: p.2).toFinset
/-- チェリーピックの条件（Lean、D_R3）：（数を宣言した場合）関数 F のどの呼び出しでも、Lean に渡された学習の繰り返しの回数は、宣言したエポック数と一致する。 -/
abbrev epochCountMatches (record : Record) (F : DeclaredTraining) (θ : DeclaredTrainingSettings) : Prop :=
  ∀ k ∈ record.trainingChecks, k.function = F.function.name → ∀ n ∈ θ.epochs.exactly?.toList, Matches k.epochRows.length n
/-- チェリーピックの条件（Lean、D_R4）：（上限を宣言した場合）関数 F のどの呼び出しでも、Lean に渡された学習の繰り返しの回数は、宣言した上限以下である。 -/
abbrev epochCountWithinLimit (record : Record) (F : DeclaredTraining) (θ : DeclaredTrainingSettings) : Prop :=
  ∀ k ∈ record.trainingChecks, k.function = F.function.name → ∀ n ∈ θ.epochs.atMost?.toList, AtMost k.epochRows.length n
/-- チェリーピックの条件（Lean、D_R4）：関数 F のどの呼び出しでも、Lean に渡された学習のデータ（値の鍵の並び）は、データ D の鍵の並びの集まりに含まれる。 -/
abbrev epochDataDeclared (record : Record) (D : List (List ObservedValue)) (F : DeclaredTraining) : Prop :=
  ∀ k ∈ record.trainingChecks, k.function = F.function.name → AtMost ({k.data} : Multiset (List String)) (D.map fun ds => ds.map (·.key))
/-- チェリーピックの条件（Lean、D_R3）：どの呼び出しのどのエポックでも、Lean に渡された学習の入力の行の集まりは、その呼び出しのデータの行の集まりと一致する。 -/
abbrev epochRowsMatch (record : Record) (F : DeclaredTraining) : Prop :=
  ∀ k ∈ record.trainingChecks, k.function = F.function.name → ∀ e ∈ k.epochRows, Matches (e : Multiset String) (record.rowsOfKeys k.data)
end Trains

/-! ### 定義 -/
/-- モデル M を、データ D で、関数 F（設定値 θ）で学習し、モデル M′ を得る。 -/
abbrev Trains (record : Record) (M : List ObservedValue) (D : List (List ObservedValue)) (F : DeclaredTraining) (θ : DeclaredTrainingSettings) (M' : List ObservedValue) : Prop :=
  CommitCondition record ∧ Trains.recorded record
  ∧ ArgumentsRead record F.function.name ∧ DigestMatches record ∧ Trains.passedToLean record
  ∧ Specification.complete record F.function.specification ∧ Specification.codeAtLocation record F.function.specification
  ∧ Specification.typesCorrespond record F.function.specification ∧ Specification.rangesMatch record F.function.specification
  ∧ Specification.configurationInCode record F.function.specification ∧ Specification.callsInConfiguration record F.function.specification
  ∧ Specification.failuresReported record F.function.specification ∧ Specification.sideEffectsDeclared record F.function.specification
  ∧ Specification.judgedPass record F.function.specification
  ∧ Trains.settingsMatch record F θ ∧ Trains.settingsInRanges record F θ
  ∧ Trains.callMaps record M D F M' ∧ Trains.onlyInputData record M D F
  ∧ Trains.epochCountMatches record F θ ∧ Trains.epochCountWithinLimit record F θ
  ∧ Trains.epochDataDeclared record D F ∧ Trains.epochRowsMatch record F
  ∧ SeedMatches record F.function.name F.seed ∧ GeneratorMatches record F.function.name F.generator

/-! ## モデル選択 -/

/-! ### 信頼性条件の定義 -/
namespace SelectsModel
/-- artifact への記録条件（公理、D_R1）：実験のプロセスの選択（関数の名前、引数（設定値）、実行された試行、渡された試行、渡されたデータ、選ばれた試行）の値は、OS レベルで観測され、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := Recorded record.artifact .osLevel (record.calls, record.trialScores)
/-- artifact からの読み取り条件（公理、D_R2）：AIRAS のパーサーは、artifact の決められた場所から記録された値を読み、機械的に Lean に渡す。 -/
abbrev passedToLean (record : Record) : Prop := PassedToLean record.artifact (record.calls, record.trialScores)
/-- コードの条件（Lean、D_R4）：関数 F のどの呼び出しでも、宣言した引数（設定値）は、Lean に渡された引数（設定値）の集まりに含まれる。 -/
abbrev functionMatches (record : Record) (F : DeclaredSelection) : Prop := SettingsMatch record F.function
/-- コードの条件（Lean、D_R4）：どの i でも、Lean に渡された選択の出力の試行 Mᵢ は、入力の試行 Θᵢ の集まりに含まれる。 -/
abbrev selectedFromTrials (Θ : List (List ObservedValue)) (M : List ObservedValue) : Prop :=
  ForEachIndex Θ M fun ts m => AtMost ({m} : Multiset ObservedValue) ts
/-- コードの条件（Lean、D_R4）：どの i でも、入力の試行 Θᵢ（試行の場所）は、Lean に渡された、評価値のある試行の集まりに含まれる。 -/
abbrev trialsScored (record : Record) (Θ : List (List ObservedValue)) (M : List ObservedValue) : Prop :=
  ForEachIndex Θ M fun ts _ => AtMost (ts.map (·.location)).toFinset (record.trialScores.map (·.1)).toFinset
/-- コードの条件（Lean、D_R4）：（大きいほどよい基準の場合）どの i でも、Lean に渡された入力の試行 Θᵢ のどの評価値も、出力の試行 Mᵢ の評価値以下である。 -/
abbrev bestByMaximum (record : Record) (Θ : List (List ObservedValue)) (F : DeclaredSelection) (M : List ObservedValue) : Prop :=
  F.maximize = true → ForEachIndex Θ M fun ts m =>
    ∀ s ∈ (List.lookup m.location record.trialScores).toList, ∀ t ∈ ts, ∀ u ∈ (List.lookup t.location record.trialScores).toList, AtMost u s
/-- コードの条件（Lean、D_R4）：（小さいほどよい基準の場合）どの i でも、Lean に渡された出力の試行 Mᵢ の評価値は、入力の試行 Θᵢ のどの評価値以下でもある。 -/
abbrev bestByMinimum (record : Record) (Θ : List (List ObservedValue)) (F : DeclaredSelection) (M : List ObservedValue) : Prop :=
  F.maximize = false → ForEachIndex Θ M fun ts m =>
    ∀ s ∈ (List.lookup m.location record.trialScores).toList, ∀ t ∈ ts, ∀ u ∈ (List.lookup t.location record.trialScores).toList, AtMost s u
/-- 入力と出力の条件（Lean、D_R4）：どの i でも、モデル Mᵢ は、試行の集まり Θᵢ を受け取った関数 F の呼び出しの戻り値の集まりに含まれる。 -/
abbrev callMaps (record : Record) (Θ : List (List ObservedValue)) (F : DeclaredSelection) (M : List ObservedValue) : Prop :=
  ForEachIndex Θ M fun ts m => AtMost ({m} : Multiset ObservedValue)
    ((record.callsWhere F.function.name fun c => ∀ t ∈ ts, t ∈ c.inputs).flatMap (·.returned))
/-- リーク防止の条件（Lean、D_R4）：関数 F のどの呼び出しでも、Lean に渡された、渡されたものの集まりは、どれか 1 つの試行の集まり Θᵢ に含まれる。 -/
abbrev onlyTrials (record : Record) (Θ : List (List ObservedValue)) (F : DeclaredSelection) : Prop :=
  ∀ c ∈ record.callsOf F.function.name, ∃ ts ∈ Θ, AtMost c.inputs.toFinset ts.toFinset
/-- チェリーピックの条件（Lean、D_R3）：（数を宣言した場合）Lean に渡された試行の実行の回数は、宣言した試行の回数と一致する。 -/
abbrev trialCountMatches (record : Record) (F : DeclaredSelection) : Prop :=
  ∀ n ∈ F.trialCount.exactly?.toList, Matches (record.callsOf F.trialFunction).length n
/-- チェリーピックの条件（Lean、D_R4）：（上限を宣言した場合）Lean に渡された試行の実行の回数は、宣言した上限以下である。 -/
abbrev trialCountWithinLimit (record : Record) (F : DeclaredSelection) : Prop :=
  ∀ n ∈ F.trialCount.atMost?.toList, AtMost (record.callsOf F.trialFunction).length n
/-- チェリーピックの条件（Lean、D_R3）：Lean に渡された、本番の run で実行された試行の数は、失敗したものも含めて、試行の集まり Θ の試行の数の合計と一致する。 -/
abbrev trialCountMatchesTrials (record : Record) (Θ : List (List ObservedValue)) (F : DeclaredSelection) : Prop :=
  Matches (record.callsOf F.trialFunction).length (Θ.map List.length).sum
/-- チェリーピックの条件（Lean、D_R4）：Lean に渡された、本番の run で実行された試行は、失敗したものも含めて、試行の集まり Θ を合わせた集まりに含まれる。 -/
abbrev trialsPassed (record : Record) (Θ : List (List ObservedValue)) (F : DeclaredSelection) : Prop :=
  AtMost ((record.callsOf F.trialFunction).flatMap (·.returned)).toFinset Θ.flatten.toFinset
end SelectsModel

/-! ### 定義 -/
/-- 試行の集まり Θ から、関数 F でモデルを選択し、モデル M を得る。 -/
abbrev SelectsModel (record : Record) (Θ : List (List ObservedValue)) (F : DeclaredSelection) (M : List ObservedValue) : Prop :=
  CommitCondition record ∧ SelectsModel.recorded record
  ∧ ArgumentsRead record F.function.name ∧ DigestMatches record ∧ SelectsModel.passedToLean record
  ∧ Specification.complete record F.function.specification ∧ Specification.codeAtLocation record F.function.specification
  ∧ Specification.typesCorrespond record F.function.specification ∧ Specification.rangesMatch record F.function.specification
  ∧ Specification.configurationInCode record F.function.specification ∧ Specification.callsInConfiguration record F.function.specification
  ∧ Specification.failuresReported record F.function.specification ∧ Specification.sideEffectsDeclared record F.function.specification
  ∧ Specification.judgedPass record F.function.specification
  ∧ SelectsModel.functionMatches record F
  ∧ SelectsModel.selectedFromTrials Θ M ∧ SelectsModel.trialsScored record Θ M
  ∧ SelectsModel.bestByMaximum record Θ F M ∧ SelectsModel.bestByMinimum record Θ F M
  ∧ SelectsModel.callMaps record Θ F M ∧ SelectsModel.onlyTrials record Θ F
  ∧ SelectsModel.trialCountMatches record F ∧ SelectsModel.trialCountWithinLimit record F
  ∧ SelectsModel.trialCountMatchesTrials record Θ F ∧ SelectsModel.trialsPassed record Θ F

/-! ## モデルの統合 -/

/-! ### 信頼性条件の定義 -/
namespace CombinesModels
/-- artifact への記録条件（公理、D_R1）：実験のプロセスの統合（関数の名前、引数、渡されたモデル、返したモデル）の値は、OS レベルで観測され、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := Recorded record.artifact .osLevel record.calls
/-- artifact からの読み取り条件（公理、D_R2）：AIRAS のパーサーは、artifact の決められた場所から記録された値を読み、機械的に Lean に渡す。 -/
abbrev passedToLean (record : Record) : Prop := PassedToLean record.artifact record.calls
/-- コードの条件（Lean、D_R4）：関数 F のどの呼び出しでも、宣言した引数は、Lean に渡された引数の集まりに含まれる。 -/
abbrev functionMatches (record : Record) (F : DeclaredCombination) : Prop := SettingsMatch record F.function
/-- 入力と出力の条件（Lean、D_R4）：どの i でも、モデル Mᵢ は、モデルの集まり Θᵢ を受け取った関数 F の呼び出しの戻り値の集まりに含まれる。 -/
abbrev callMaps (record : Record) (Θ : List (List ObservedValue)) (F : DeclaredCombination) (M : List ObservedValue) : Prop :=
  ForEachIndex Θ M fun ts m => AtMost ({m} : Multiset ObservedValue)
    ((record.callsWhere F.function.name fun c => ∀ t ∈ ts, t ∈ c.inputs).flatMap (·.returned))
/-- リーク防止の条件（Lean、D_R4）：関数 F のどの呼び出しでも、Lean に渡された、渡されたものの集まりは、どれか 1 つのモデルの集まり Θᵢ に含まれる。 -/
abbrev onlyModels (record : Record) (Θ : List (List ObservedValue)) (F : DeclaredCombination) : Prop :=
  ∀ c ∈ record.callsOf F.function.name, ∃ ts ∈ Θ, AtMost c.inputs.toFinset ts.toFinset
/-- 宣言一致の条件（Lean、D_R3）：どの i でも、モデルの集まり Θᵢ のモデルの数は、宣言した数と一致する。 -/
abbrev modelCountMatches (F : DeclaredCombination) (Θ : List (List ObservedValue)) : Prop := ∀ ts ∈ Θ, Matches ts.length F.modelCount
end CombinesModels

/-! ### 定義 -/
/-- モデルの集まり Θ を、関数 F で統合し、モデル M を得る。 -/
abbrev CombinesModels (record : Record) (Θ : List (List ObservedValue)) (F : DeclaredCombination) (M : List ObservedValue) : Prop :=
  CommitCondition record ∧ CombinesModels.recorded record
  ∧ ArgumentsRead record F.function.name ∧ DigestMatches record ∧ CombinesModels.passedToLean record
  ∧ Specification.complete record F.function.specification ∧ Specification.codeAtLocation record F.function.specification
  ∧ Specification.typesCorrespond record F.function.specification ∧ Specification.rangesMatch record F.function.specification
  ∧ Specification.configurationInCode record F.function.specification ∧ Specification.callsInConfiguration record F.function.specification
  ∧ Specification.failuresReported record F.function.specification ∧ Specification.sideEffectsDeclared record F.function.specification
  ∧ Specification.judgedPass record F.function.specification
  ∧ CombinesModels.functionMatches record F ∧ CombinesModels.callMaps record Θ F M
  ∧ CombinesModels.onlyModels record Θ F ∧ CombinesModels.modelCountMatches F Θ

/-! ## モデルの保存・読み込み -/

/-! ### 信頼性条件の定義 -/
namespace SavesAndLoadsModel
/-- artifact への記録条件（公理、D_R1）：実験のプロセスの保存と読み込み（関数の名前、引数（保存先のパス）、渡されたモデル、呼ばれた時点、読み込んだファイル、返したモデル）の値は、OS レベルで観測され、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := Recorded record.artifact .osLevel (record.calls, record.saveEpochs)
/-- artifact からの読み取り条件（公理、D_R2）：AIRAS のパーサーは、artifact の決められた場所から記録された値を読み、機械的に Lean に渡す。 -/
abbrev passedToLean (record : Record) : Prop := PassedToLean record.artifact (record.calls, record.saveEpochs)
/-- コードの条件（Lean、D_R4）：関数 F の保存のどの呼び出しでも、宣言した引数（保存先のパス）は、Lean に渡された引数の集まりに含まれる。 -/
abbrev functionMatches (record : Record) (F : DeclaredSaveLoad) : Prop := SettingsMatch record F.save
/-- 入力と出力の条件（Lean、D_R4）：宣言した保存先のパスは、モデル M を受け取った関数 F の保存の呼び出しが書き込んだファイルの場所の集まりに含まれる。 -/
abbrev saveMaps (record : Record) (M : ObservedValue) (F : DeclaredSaveLoad) : Prop :=
  AtMost ({F.path} : Multiset String) (((record.callsWhere F.save.name fun c => M ∈ c.inputs).flatMap (·.writes)).map (·.location))
/-- 入力と出力の条件（Lean、D_R4）：モデル M′ は、宣言した保存先のパスのファイルを読んだ関数 F の読み込みの呼び出しの戻り値の集まりに含まれる。 -/
abbrev loadMaps (record : Record) (F : DeclaredSaveLoad) (M' : ObservedValue) : Prop :=
  AtMost ({M'} : Multiset ObservedValue) ((record.callsWhere F.load fun c => ∃ r ∈ c.reads, r.location = F.path).flatMap (·.returned))
/-- 入力と出力の条件（Lean、D_R3）：宣言したパスへのどの保存とどの読み込みでも、Lean に渡された、読み込んだファイルのチェックサムは、保存したファイルのチェックサムと一致する。 -/
abbrev savedFileLoaded (record : Record) (F : DeclaredSaveLoad) : Prop :=
  ∀ c ∈ record.callsOf F.save.name, ∀ w ∈ c.writes, w.location = F.path →
    ∀ c' ∈ record.callsOf F.load, ∀ r ∈ c'.reads, r.location = F.path → Matches r.checksum w.checksum
/-- チェリーピックの条件（Lean、D_R3）：Lean に渡された、保存の呼び出しの時点の数は、保存の呼び出しの数と一致する。 -/
abbrev saveEpochCountMatches (record : Record) (F : DeclaredSaveLoad) : Prop :=
  Matches (record.saveEpochs.filter (·.1 == F.save.name)).length (record.callsOf F.save.name).length
/-- チェリーピックの条件（Lean、D_R3）：どの保存の呼び出しでも、Lean に渡された時点は、宣言したエポック数と一致する。 -/
abbrev saveEpochMatches (record : Record) (F : DeclaredSaveLoad) : Prop :=
  ∀ p ∈ record.saveEpochs, p.1 = F.save.name → Matches p.2 F.epoch
end SavesAndLoadsModel

/-! ### 定義 -/
/-- モデル M を、関数 F で保存し、読み込み、モデル M′ を得る。 -/
abbrev SavesAndLoadsModel (record : Record) (M : ObservedValue) (F : DeclaredSaveLoad) (M' : ObservedValue) : Prop :=
  CommitCondition record ∧ SavesAndLoadsModel.recorded record
  ∧ ArgumentsRead record F.save.name ∧ DigestMatches record ∧ SavesAndLoadsModel.passedToLean record
  ∧ Specification.complete record F.save.specification ∧ Specification.codeAtLocation record F.save.specification
  ∧ Specification.typesCorrespond record F.save.specification ∧ Specification.rangesMatch record F.save.specification
  ∧ Specification.configurationInCode record F.save.specification ∧ Specification.callsInConfiguration record F.save.specification
  ∧ Specification.failuresReported record F.save.specification ∧ Specification.sideEffectsDeclared record F.save.specification
  ∧ Specification.judgedPass record F.save.specification
  ∧ SavesAndLoadsModel.functionMatches record F
  ∧ SavesAndLoadsModel.saveMaps record M F ∧ SavesAndLoadsModel.loadMaps record F M' ∧ SavesAndLoadsModel.savedFileLoaded record F
  ∧ SavesAndLoadsModel.saveEpochCountMatches record F ∧ SavesAndLoadsModel.saveEpochMatches record F

/-! ## 推論・予測 -/

/-! ### 信頼性条件の定義 -/
namespace Infers
/-- artifact への記録条件（公理、D_R1）：実験のプロセスの推論（関数の名前、引数（設定値）、渡されたモデル、推論の後のモデル、推論のモード、渡されたデータ、返した予測値、渡されたシード、使われた乱数生成器の名前）の値は、OS レベルで観測され、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := Recorded record.artifact .osLevel (record.calls, record.modelStates)
/-- artifact からの読み取り条件（公理、D_R2）：AIRAS のパーサーは、artifact の決められた場所から記録された値を読み、機械的に Lean に渡す。 -/
abbrev passedToLean (record : Record) : Prop := PassedToLean record.artifact (record.calls, record.modelStates)
/-- コードの条件（Lean、D_R4）：関数 F のどの呼び出しでも、宣言した引数（設定値）は、Lean に渡された引数（設定値）の集まりに含まれる。 -/
abbrev functionMatches (record : Record) (F : DeclaredInference) : Prop := SettingsMatch record F.function
/-- 入力と出力の条件（Lean、D_R4）：どの i でも、予測値 Ŷᵢ は、モデル Mᵢ とデータ Dᵢ を受け取った関数 F の呼び出しの戻り値の集まりに含まれる。 -/
abbrev callMaps (record : Record) (M : List ObservedValue) (D : List (List ObservedValue)) (F : DeclaredInference) (Yhat : List (List ObservedValue)) : Prop :=
  ForEachIndex₃ M D Yhat fun m d y => AtMost ({y} : Multiset (List ObservedValue))
    ((record.callsWhere F.function.name fun c => m ∈ c.inputs ∧ ∀ v ∈ d, v ∈ c.inputs).map (·.returned))
/-- リーク防止の条件（Lean、D_R5）：関数 F のどの呼び出しでも、Lean に渡された推論の入力のデータの項目に、宣言した目的変数の項目は含まれていない。 -/
abbrev noTargetsInInput (record : Record) (F : DeclaredInference) : Prop :=
  ∀ c ∈ record.callsOf F.function.name, ∀ d ∈ c.inputs, NoneIn d.fields F.targets
/-- リーク防止の条件（Lean、D_R3）：Lean に渡された、推論の前後のモデルの記録の数は、関数 F の呼び出しの数と一致する。 -/
abbrev modelStateCountMatches (record : Record) (F : DeclaredInference) : Prop :=
  Matches (record.modelStates.filter (·.function == F.function.name)).length (record.callsOf F.function.name).length
/-- リーク防止の条件（Lean、D_R3）：関数 F のどの呼び出しでも、Lean に渡された推論の後のモデルは、Lean に渡された推論の前のモデルと一致する。 -/
abbrev modelUnchanged (record : Record) (F : DeclaredInference) : Prop :=
  ∀ s ∈ record.modelStates, s.function = F.function.name → Matches s.after s.before
/-- リーク防止の条件（Lean、D_R3）：関数 F のどの呼び出しでも、Lean に渡された推論のモード（学習モードか、評価モードか）は、宣言したモードと一致する。 -/
abbrev modeMatches (record : Record) (F : DeclaredInference) : Prop :=
  ∀ s ∈ record.modelStates, s.function = F.function.name → Matches s.mode F.mode
end Infers

/-! ### 定義 -/
/-- モデル M で、データ D を、関数 F で推論し、予測値 Ŷ を得る。 -/
abbrev Infers (record : Record) (M : List ObservedValue) (D : List (List ObservedValue)) (F : DeclaredInference) (Yhat : List (List ObservedValue)) : Prop :=
  CommitCondition record ∧ Infers.recorded record
  ∧ ArgumentsRead record F.function.name ∧ DigestMatches record ∧ Infers.passedToLean record
  ∧ Specification.complete record F.function.specification ∧ Specification.codeAtLocation record F.function.specification
  ∧ Specification.typesCorrespond record F.function.specification ∧ Specification.rangesMatch record F.function.specification
  ∧ Specification.configurationInCode record F.function.specification ∧ Specification.callsInConfiguration record F.function.specification
  ∧ Specification.failuresReported record F.function.specification ∧ Specification.sideEffectsDeclared record F.function.specification
  ∧ Specification.judgedPass record F.function.specification
  ∧ Infers.functionMatches record F ∧ Infers.callMaps record M D F Yhat ∧ Infers.noTargetsInInput record F
  ∧ Infers.modelStateCountMatches record F ∧ Infers.modelUnchanged record F ∧ Infers.modeMatches record F
  ∧ SeedMatches record F.function.name F.seed ∧ GeneratorMatches record F.function.name F.generator

/-! ## 推論サーバー -/

/-! ### 信頼性条件の定義 -/
namespace RunsInferenceServer
/-- artifact への記録条件（公理、D_R1）：実験の前にダウンロードした推論サーバーのアーカイブ（URL またはパス、ファイルのチェックサム）の値は、プロセスの外で観測され、artifact に記録される。 -/
abbrev archiveRecorded (record : Record) : Prop := Recorded record.artifact .outsideProcess record.server.archive
/-- artifact への記録条件（公理、D_R1）：推論サーバーの実行（実行コマンド、引数）の値は、推論サーバーのプロセスの起動時の受け渡しで観測され、artifact に記録される。 -/
abbrev executionRecorded (record : Record) : Prop := Recorded record.artifact .processStart record.server.command
/-- artifact への記録条件（公理、D_R1）：推論サーバーの並列数（スレッド数、プロセス数、使う GPU の数）の値は、推論サーバーのプロセスの起動時の受け渡しで観測され、artifact に記録される。 -/
abbrev parallelismRecorded (record : Record) : Prop := Recorded record.artifact .processStart record.server.parallelism
/-- artifact への記録条件（公理、D_R1）：推論サーバーのプロセス（スレッド数、プロセス数、GPU を使うプロセスの数、メモリ使用量）の値は、実行中の読み取りで観測され、artifact に記録される。 -/
abbrev usageRecorded (record : Record) : Prop := Recorded record.artifact .whileRunning record.server.sampledUsage
/-- artifact への記録条件（公理、D_R1）：推論サーバーのプロセスの最大メモリ使用量の値は、終了時の受け取りで観測され、artifact に記録される。 -/
abbrev maxMemoryRecorded (record : Record) : Prop := Recorded record.artifact .processEnd record.server.maxMemoryMebibytes
/-- artifact への記録条件（公理、D_R1）：推論サーバーが問い合わせまたは出力で答えた値（応答した場所、コンテキスト長、リクエストの同時処理数）は、起動の後にプロセスの外で観測され、artifact に記録される。 -/
abbrev answerRecorded (record : Record) : Prop :=
  Recorded record.artifact .outsideProcess (record.server.address, record.server.contextLength, record.server.concurrentRequestCount)
/-- artifact への記録条件（公理、D_R1）：推論サーバーが読み込んだと答えたパスのファイル（フォルダなら中のすべてのファイル）のチェックサムの値は、プロセスの外で観測され、artifact に記録される。 -/
abbrev loadedModelRecorded (record : Record) : Prop := Recorded record.artifact .outsideProcess record.server.loadedModelChecksum
/-- artifact への記録条件（公理、D_R1）：推論サーバーの出力のうち、宣言した形の行（リクエストの処理の行など）の値は、プロセスの外で観測され、artifact に記録される。 -/
abbrev logRecorded (record : Record) : Prop :=
  Recorded record.artifact .outsideProcess (record.server.processedRequestCount, record.server.chatTemplateCheck)
/-- artifact からの読み取り条件（公理、D_R2）：AIRAS のパーサーは、artifact の決められた場所から記録された値を読み、機械的に Lean に渡す。 -/
abbrev passedToLean (record : Record) : Prop := PassedToLean record.artifact (record.server, record.exchanges)
/-- 入力と出力の条件（Lean、D_R3）：Lean に渡された、推論サーバーが読み込んだモデルのファイルのチェックサムは、ファイル Z のチェックサムと一致する。 -/
abbrev loadedModelMatches (record : Record) (Z : ObservedFile) : Prop := Matches record.server.loadedModelChecksum Z.checksum
/-- 入力と出力の条件（Lean、D_R3）：Lean に渡された chat template の照合の結果（ひな形のチェックサム、思考の有無、合わなかったプロンプトの数）は、宣言した chat template と思考の有無を当てたものと一致する場合の値（宣言したチェックサム、宣言した思考の有無、0）と一致する。 -/
abbrev chatTemplateApplied (record : Record) (H : DeclaredInferenceServer) : Prop :=
  Matches (record.server.chatTemplateCheck.templateChecksum, record.server.chatTemplateCheck.thinking,
      record.server.chatTemplateCheck.mismatchedPromptCount)
    (H.chatTemplateChecksum, H.thinking, 0)
/-- 入力と出力の条件（Lean、D_R3）：どのレスポンスでも、Lean に渡された、推論サーバーがコンテキスト長に達して生成を打ち切ったかどうかは、false と一致する。 -/
abbrev noTruncation (record : Record) : Prop := ∀ e ∈ record.exchanges, Matches e.truncated false
/-- 入力と出力の条件（Lean、D_R3）：Lean に渡された、推論サーバーが処理したリクエストの数は、中継が記録したリクエストの数と一致する。 -/
abbrev processedCountMatches (record : Record) : Prop := Matches record.server.processedRequestCount record.exchanges.length
/-- 宣言一致の条件（Lean、D_R3）：Lean に渡された推論サーバーのアーカイブのチェックサムは、宣言したチェックサムと一致する。 -/
abbrev archiveMatches (record : Record) (H : DeclaredInferenceServer) : Prop := Matches record.server.archive.checksum H.archiveChecksum
/-- 宣言一致の条件（Lean、D_R3）：Lean に渡された推論サーバーの実行の値（実行コマンド、引数）は、宣言した実行の値と一致する。 -/
abbrev commandMatches (record : Record) (H : DeclaredInferenceServer) : Prop := Matches record.server.command H.command
/-- 宣言一致の条件（Lean、D_R3）：Lean に渡された推論サーバーの並列数は、宣言した並列数と一致する。 -/
abbrev parallelismMatches (record : Record) (H : DeclaredInferenceServer) : Prop := Matches record.server.parallelism H.parallelism
/-- 宣言一致の条件（Lean、D_R4）：Lean に渡された推論サーバーの実行中の値（スレッド数、プロセス数、GPU を使うプロセスの数）は、Lean に渡された推論サーバーの並列数（スレッド数 × プロセス数、プロセス数、GPU の数）以下である。 -/
abbrev usageWithinParallelism (record : Record) : Prop :=
  AtMost (record.server.sampledUsage.peakThreadCount, record.server.sampledUsage.peakProcessCount, record.server.sampledUsage.peakGpuProcessCount)
    (record.server.parallelism.threadCount * record.server.parallelism.processCount, record.server.parallelism.processCount,
      record.server.parallelism.gpuCount)
/-- 宣言一致の条件（Lean、D_R4）：Lean に渡された推論サーバーの実行中のメモリ使用量は、Lean に渡された推論サーバーの最大メモリ使用量以下である。 -/
abbrev usageWithinMaxMemory (record : Record) : Prop :=
  AtMost record.server.sampledUsage.peakMemoryMebibytes record.server.maxMemoryMebibytes
/-- 宣言一致の条件（Lean、D_R4）：Lean に渡された推論サーバーの最大メモリ使用量は、宣言した上限以下である。 -/
abbrev maxMemoryWithinLimit (record : Record) (H : DeclaredInferenceServer) : Prop :=
  AtMost record.server.maxMemoryMebibytes H.memoryUsageLimitMebibytes
/-- 宣言一致の条件（Lean、D_R3）：Lean に渡された推論サーバーのコンテキスト長は、宣言したコンテキスト長と一致する。 -/
abbrev contextLengthMatches (record : Record) (H : DeclaredInferenceServer) : Prop := Matches record.server.contextLength H.contextLength
/-- 宣言一致の条件（Lean、D_R3）：Lean に渡された推論サーバーのリクエストの同時処理数は、宣言した同時処理数と一致する。 -/
abbrev concurrencyMatches (record : Record) (H : DeclaredInferenceServer) : Prop :=
  Matches record.server.concurrentRequestCount H.concurrentRequestCount
/-- 宣言一致の条件（Lean、D_R3）：どのリクエストでも、Lean に渡された、推論サーバーがキャッシュから使い回したトークンの数は、0 と一致する。 -/
abbrev noCachedTokens (record : Record) : Prop := ∀ e ∈ record.exchanges, Matches e.cachedTokenCount 0
end RunsInferenceServer

/-! ### 定義 -/
/-- 推論サーバー H で、ファイル Z のモデルを動かす。 -/
abbrev RunsInferenceServer (record : Record) (H : DeclaredInferenceServer) (Z : ObservedFile) : Prop :=
  CommitCondition record
  ∧ RunsInferenceServer.archiveRecorded record ∧ RunsInferenceServer.executionRecorded record
  ∧ RunsInferenceServer.parallelismRecorded record ∧ RunsInferenceServer.usageRecorded record
  ∧ RunsInferenceServer.maxMemoryRecorded record ∧ RunsInferenceServer.answerRecorded record
  ∧ RunsInferenceServer.loadedModelRecorded record ∧ RunsInferenceServer.logRecorded record
  ∧ DigestMatches record ∧ RunsInferenceServer.passedToLean record
  ∧ RunsInferenceServer.loadedModelMatches record Z ∧ RunsInferenceServer.chatTemplateApplied record H
  ∧ RunsInferenceServer.noTruncation record ∧ RunsInferenceServer.processedCountMatches record
  ∧ RunsInferenceServer.archiveMatches record H ∧ RunsInferenceServer.commandMatches record H
  ∧ RunsInferenceServer.parallelismMatches record H ∧ RunsInferenceServer.usageWithinParallelism record
  ∧ RunsInferenceServer.usageWithinMaxMemory record ∧ RunsInferenceServer.maxMemoryWithinLimit record H
  ∧ RunsInferenceServer.contextLengthMatches record H ∧ RunsInferenceServer.concurrencyMatches record H
  ∧ RunsInferenceServer.noCachedTokens record

/-! ## プロンプトの作成 -/

/-! ### 信頼性条件の定義 -/
namespace CreatesPrompts
/-- artifact への記録条件（公理、D_R1）：実験のプロセスのプロンプトの作成（読み書きした関数、読み書きしたファイル、呼び出しのプロセスと順番、プロセスの親子と起動・終了の順番）の値は、OS レベルで観測され、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := Recorded record.artifact .osLevel (record.calls, record.processes, record.folderOperations)
/-- artifact からの読み取り条件（公理、D_R2）：AIRAS のパーサーは、artifact の決められた場所から記録された値を読み、機械的に Lean に渡す。 -/
abbrev passedToLean (record : Record) : Prop := PassedToLean record.artifact (record.calls, record.processes, record.folderOperations)
/-- コードの条件（Lean、D_R3）：Lean に渡されたプロンプトの書き込みの関数の並びは、宣言した関数の並びと一致する。 -/
abbrev promptWritersMatch (record : Record) (F : DeclaredPromptCreation) : Prop := FolderUse.functionsMatch record "write" F.promptWrites
/-- コードの条件（Lean、D_R3）：（数を宣言した場合）どの関数でも、Lean に渡されたプロンプトの書き込みのファイルの数は、宣言した数と一致する。 -/
abbrev promptWriteCountsMatch (record : Record) (F : DeclaredPromptCreation) : Prop := FolderUse.countsMatch record "write" F.promptWrites
/-- コードの条件（Lean、D_R4）：（上限を宣言した場合）どの関数でも、Lean に渡されたプロンプトの書き込みのファイルの数は、宣言した上限以下である。 -/
abbrev promptWriteCountsWithinLimit (record : Record) (F : DeclaredPromptCreation) : Prop :=
  FolderUse.countsWithinLimit record "write" F.promptWrites
/-- 入力と出力の条件（Lean、D_R4）：どの i でも、プロンプト Pᵢ は、データ Dᵢ を読んだ関数 F の呼び出しが書き込んだプロンプトの集まりに含まれる。 -/
abbrev callsMap (record : Record) (D : List (List ObservedValue)) (F : DeclaredPromptCreation) (P : List ObservedValue) : Prop :=
  ForEachIndex D P fun d p => AtMost ({p} : Multiset ObservedValue)
    ((record.callsWhere F.function.name fun c => ∀ v ∈ d, v ∈ c.inputs).flatMap (·.writes))
/-- 入力と出力の条件（Lean、D_R4）：どの i でも、プロンプト Pᵢ を書いた関数 F のどれかの呼び出しで、データ Wᵢ の集まりは、Lean に渡された、渡されたものの集まりに含まれる。 -/
abbrev requiredDataPassed (record : Record) (W : List (List ObservedValue)) (F : DeclaredPromptCreation) (P : List ObservedValue) : Prop :=
  ForEachIndex W P fun w p => ∃ c ∈ record.callsWhere F.function.name (fun c => p ∈ c.writes), AtMost w.toFinset c.inputs.toFinset
/-- 入力と出力の条件（Lean、D_R4）：どの i でも、プロンプト Pᵢ を書いた関数 F のどの呼び出しでも、Lean に渡された、渡されたもののうち W に入るものの集まりは、Wᵢ の集まりに含まれる。 -/
abbrev onlyOwnRequiredData (record : Record) (W : List (List ObservedValue)) (F : DeclaredPromptCreation) (P : List ObservedValue) : Prop :=
  ForEachIndex W P fun w p => ∀ c ∈ record.callsWhere F.function.name (fun c => p ∈ c.writes),
    AtMost (c.inputs.filter fun x => decide (x ∈ W.flatten)).toFinset w.toFinset
/-- 入力と出力の条件（Lean、D_R3）：（ひな形を使う場合）Lean に渡された、ひな形の照合の結果（データとプロンプトの組、合わなかった組）は、宣言したプロンプトのひな形に、どの i でもデータ Dᵢ を埋め込んだものがプロンプト Pᵢ である場合の値（D と P の組、空）と一致する。 -/
abbrev templateApplied (record : Record) (D : List (List ObservedValue)) (F : DeclaredPromptCreation) (P : List ObservedValue) : Prop :=
  ∀ t ∈ F.template.toList,
    Matches ((record.promptTemplateChecks.find? fun k => k.template == t.template && k.placeholder == t.placeholder).map
        fun k => (k.pairs, k.mismatched))
      (some (D.zip P, []))
end CreatesPrompts

/-! ### 定義 -/
/-- データ D から、関数 F で、プロンプト P を作る（どの i でも、データ Wᵢ はプロンプト Pᵢ を書く呼び出しに渡す）。 -/
abbrev CreatesPrompts (record : Record) (D : List (List ObservedValue)) (W : List (List ObservedValue)) (F : DeclaredPromptCreation) (P : List ObservedValue) : Prop :=
  CommitCondition record ∧ CreatesPrompts.recorded record
  ∧ ArgumentsRead record F.function.name ∧ DigestMatches record ∧ CreatesPrompts.passedToLean record
  ∧ Specification.complete record F.function.specification ∧ Specification.codeAtLocation record F.function.specification
  ∧ Specification.typesCorrespond record F.function.specification ∧ Specification.rangesMatch record F.function.specification
  ∧ Specification.configurationInCode record F.function.specification ∧ Specification.callsInConfiguration record F.function.specification
  ∧ Specification.failuresReported record F.function.specification ∧ Specification.sideEffectsDeclared record F.function.specification
  ∧ Specification.judgedPass record F.function.specification
  ∧ CreatesPrompts.promptWritersMatch record F ∧ CreatesPrompts.promptWriteCountsMatch record F
  ∧ CreatesPrompts.promptWriteCountsWithinLimit record F
  ∧ CallsInSeries record F.function.name ∧ CallsWithinSeriesLimit record F.function.name F.perSeriesLimit
  ∧ CreatesPrompts.callsMap record D F P ∧ CreatesPrompts.requiredDataPassed record W F P ∧ CreatesPrompts.onlyOwnRequiredData record W F P
  ∧ CreatesPrompts.templateApplied record D F P

/-! ## LLM の呼び出し -/

/-! ### 信頼性条件の定義 -/
namespace CallsLlm
/-- artifact への記録条件（公理、D_R1）：実験のプロセスの LLM の呼び出し（読み書きした関数、読み書きしたファイル、接続先、呼び出しのプロセスと順番、プロセスの親子と起動・終了の順番）の値は、OS レベルで観測され、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop :=
  Recorded record.artifact .osLevel (record.calls, record.processes, record.folderOperations, record.connections)
/-- artifact への記録条件（公理、D_R1）：実験のプロセスの通信（送り先、リクエスト、レスポンス）の値は、プロセスの外の中継で観測され、artifact に記録される。 -/
abbrev exchangesRecorded (record : Record) : Prop := Recorded record.artifact .relay record.exchanges
/-- artifact への記録条件（Lean、D_R3）：Lean に渡された実験のプロセスの接続先は、宣言した接続先（中継）と一致する。 -/
abbrev connectionsOnlyRelay (record : Record) (F : DeclaredLlmCall) : Prop := Matches record.connections F.connections
/-- artifact からの読み取り条件（公理、D_R2）：AIRAS のパーサーは、artifact の決められた場所から記録された値を読み、機械的に Lean に渡す。 -/
abbrev passedToLean (record : Record) : Prop :=
  PassedToLean record.artifact (record.calls, record.processes, record.folderOperations, record.connections, record.exchanges)
/-- コードの条件（Lean、D_R3）：Lean に渡されたレスポンスの書き込みの関数の並びは、宣言した関数の並びと一致する。 -/
abbrev responseWritersMatch (record : Record) (F : DeclaredLlmCall) : Prop := FolderUse.functionsMatch record "write" F.responseWrites
/-- コードの条件（Lean、D_R3）：（数を宣言した場合）どの関数でも、Lean に渡されたレスポンスの書き込みのファイルの数は、宣言した数と一致する。 -/
abbrev responseWriteCountsMatch (record : Record) (F : DeclaredLlmCall) : Prop := FolderUse.countsMatch record "write" F.responseWrites
/-- コードの条件（Lean、D_R4）：（上限を宣言した場合）どの関数でも、Lean に渡されたレスポンスの書き込みのファイルの数は、宣言した上限以下である。 -/
abbrev responseWriteCountsWithinLimit (record : Record) (F : DeclaredLlmCall) : Prop :=
  FolderUse.countsWithinLimit record "write" F.responseWrites
/-- コードの条件（Lean、D_R3）：どのリクエストでも、Lean に渡されたリクエストの送り先と設定（モデルの名前、出力の上限）は、宣言した送り先と設定と一致する。 -/
abbrev requestsMatch (record : Record) (F : DeclaredLlmCall) (θ : DeclaredLlmSettings) : Prop :=
  ∀ e ∈ record.exchangesOf F.function.name, Matches (e.upstream, e.settings) (F.endpoint, θ.request)
/-- コードの条件（Lean、D_R3）：Lean に渡されたプロンプトの読み込みの関数の並びは、宣言した関数の並びと一致する。 -/
abbrev promptReadersMatch (record : Record) (F : DeclaredLlmCall) : Prop := FolderUse.functionsMatch record "read" F.promptReads
/-- コードの条件（Lean、D_R3）：（数を宣言した場合）どの関数でも、Lean に渡されたプロンプトの読み込みのファイルの数は、宣言した数と一致する。 -/
abbrev promptReadCountsMatch (record : Record) (F : DeclaredLlmCall) : Prop := FolderUse.countsMatch record "read" F.promptReads
/-- コードの条件（Lean、D_R4）：（上限を宣言した場合）どの関数でも、Lean に渡されたプロンプトの読み込みのファイルの数は、宣言した上限以下である。 -/
abbrev promptReadCountsWithinLimit (record : Record) (F : DeclaredLlmCall) : Prop := FolderUse.countsWithinLimit record "read" F.promptReads
/-- 入力と出力の条件（Lean、D_R3）：Lean に渡された、関数 F のリクエストのプロンプトの集まりは、プロンプト P の集まりと一致する。 -/
abbrev requestPromptsMatch (record : Record) (P : List ObservedValue) (F : DeclaredLlmCall) : Prop :=
  Matches ((record.exchangesOf F.function.name).map (fun e => some e.prompt) : Multiset (Option String)) (P.map (·.checksum))
/-- 入力と出力の条件（Lean、D_R3）：Lean に渡された、関数 F が書き込んだレスポンスの集まりは、中継が記録したレスポンスの集まりと一致する。 -/
abbrev writtenResponsesMatchRelay (record : Record) (F : DeclaredLlmCall) : Prop :=
  Matches ((((record.callsOf F.function.name).flatMap (·.writes)).map (·.checksum)) : Multiset (Option String))
    ((record.exchangesOf F.function.name).map (fun e => some e.response))
/-- 入力と出力の条件（Lean、D_R4）：どの i でも、レスポンス Aᵢ は、プロンプト Pᵢ を読んだ関数 F の呼び出しが書き込んだレスポンスの集まりに含まれる。 -/
abbrev callsMap (record : Record) (P : List ObservedValue) (F : DeclaredLlmCall) (A : List ObservedValue) : Prop :=
  ForEachIndex P A fun p a => AtMost ({a} : Multiset ObservedValue)
    ((record.callsWhere F.function.name fun c => p ∈ c.inputs).flatMap (·.writes))
/-- 宣言一致の条件（Lean、D_R3）：成功したどのレスポンスでも、Lean に渡されたレスポンスのモデルの名前は、宣言したモデルの名前と一致する。 -/
abbrev modelMatches (record : Record) (F : DeclaredLlmCall) (M : String) : Prop :=
  ∀ e ∈ record.exchangesOf F.function.name, e.status = 200 → Matches e.model M
/-- 宣言一致の条件（Lean、D_R3）：成功したどのレスポンスでも、Lean に渡された推論サーバーの応答のサンプリングの設定値（温度、top-k、top-p、min-p、繰り返しのペナルティ、サンプラーの並び）は、宣言した設定値と一致する。 -/
abbrev samplingMatches (record : Record) (F : DeclaredLlmCall) (θ : DeclaredLlmSettings) : Prop :=
  ∀ e ∈ record.exchangesOf F.function.name, e.status = 200 → Matches e.sampling θ.sampling
/-- 宣言一致の条件（Lean、D_R4）：Lean に渡された、検証機構が起動した推論サーバーの場所の長さは、1 以上である。 -/
abbrev serverStarted (record : Record) : Prop := AtMost 1 record.server.address.length
/-- 宣言一致の条件（Lean、D_R3）：どのリクエストでも、Lean に渡された、送り先が検証機構が起動した推論サーバーの場所から始まるかどうかは、true と一致する。 -/
abbrev sentToStartedServer (record : Record) (F : DeclaredLlmCall) : Prop :=
  ∀ e ∈ record.exchangesOf F.function.name, Matches (e.upstream.startsWith (record.server.address ++ "/")) true
/-- リーク防止の条件（Lean、D_R3）：どのリクエストでも、Lean に渡された、プロンプトにある正解のデータ（正解だけにある行）の行の数は、0 と一致する。 -/
abbrev noAnswerInPrompts (record : Record) (F : DeclaredLlmCall) : Prop :=
  ∀ e ∈ record.exchangesOf F.function.name, Matches e.answerLineCount 0
/-- チェリーピックの条件（Lean、D_R3）：（数を宣言した場合）Lean に渡された呼び出しの数は、失敗した呼び出しも含めて、宣言した数と一致する。 -/
abbrev requestCountMatches (record : Record) (F : DeclaredLlmCall) : Prop :=
  ∀ n ∈ F.requestCount.exactly?.toList, Matches (record.exchangesOf F.function.name).length n
/-- チェリーピックの条件（Lean、D_R4）：（上限を宣言した場合）Lean に渡された呼び出しの数は、失敗した呼び出しも含めて、宣言した上限以下である。 -/
abbrev requestCountWithinLimit (record : Record) (F : DeclaredLlmCall) : Prop :=
  ∀ n ∈ F.requestCount.atMost?.toList, AtMost (record.exchangesOf F.function.name).length n
/-- 乱数の条件（Lean、D_R3）：成功したどのレスポンスでも、Lean に渡されたシードは、宣言したシードと一致する。 -/
abbrev seedMatches (record : Record) (F : DeclaredLlmCall) (θ : DeclaredLlmSettings) : Prop :=
  ∀ e ∈ record.exchangesOf F.function.name, e.status = 200 → Matches e.seed θ.seed
/-- 乱数の条件（Lean、D_R3）：成功したどのレスポンスでも、Lean に渡された、推論サーバーが返した版は、宣言した版と一致する。 -/
abbrev serverVersionMatches (record : Record) (F : DeclaredLlmCall) (θ : DeclaredLlmSettings) : Prop :=
  ∀ e ∈ record.exchangesOf F.function.name, e.status = 200 → Matches e.serverVersion θ.serverVersion
end CallsLlm

/-! ### 定義 -/
/-- プロンプト P を、関数 F で、LLM（モデル M、設定値 θ）に送り、レスポンス A を受け取る。 -/
abbrev CallsLlm (record : Record) (P : List ObservedValue) (F : DeclaredLlmCall) (M : String) (θ : DeclaredLlmSettings) (A : List ObservedValue) : Prop :=
  CommitCondition record ∧ CallsLlm.recorded record ∧ CallsLlm.exchangesRecorded record ∧ CallsLlm.connectionsOnlyRelay record F
  ∧ ArgumentsRead record F.function.name ∧ DigestMatches record ∧ CallsLlm.passedToLean record
  ∧ Specification.complete record F.function.specification ∧ Specification.codeAtLocation record F.function.specification
  ∧ Specification.typesCorrespond record F.function.specification ∧ Specification.rangesMatch record F.function.specification
  ∧ Specification.configurationInCode record F.function.specification ∧ Specification.callsInConfiguration record F.function.specification
  ∧ Specification.failuresReported record F.function.specification ∧ Specification.sideEffectsDeclared record F.function.specification
  ∧ Specification.judgedPass record F.function.specification
  ∧ CallsLlm.responseWritersMatch record F ∧ CallsLlm.responseWriteCountsMatch record F ∧ CallsLlm.responseWriteCountsWithinLimit record F
  ∧ CallsLlm.requestsMatch record F θ
  ∧ CallsLlm.promptReadersMatch record F ∧ CallsLlm.promptReadCountsMatch record F ∧ CallsLlm.promptReadCountsWithinLimit record F
  ∧ CallsInSeries record F.function.name ∧ CallsWithinSeriesLimit record F.function.name F.perSeriesLimit
  ∧ CallsLlm.requestPromptsMatch record P F ∧ CallsLlm.writtenResponsesMatchRelay record F ∧ CallsLlm.callsMap record P F A
  ∧ FromEarlierInSeries record F.function.name P
  ∧ CallsLlm.modelMatches record F M ∧ CallsLlm.samplingMatches record F θ
  ∧ CallsLlm.serverStarted record ∧ CallsLlm.sentToStartedServer record F
  ∧ CallsLlm.noAnswerInPrompts record F ∧ CallsLlm.requestCountMatches record F ∧ CallsLlm.requestCountWithinLimit record F
  ∧ CallsLlm.seedMatches record F θ ∧ CallsLlm.serverVersionMatches record F θ

/-! ## LLM の出力 -/

/-! ### 信頼性条件の定義 -/
namespace ExtractsOutputs
/-- artifact への記録条件（公理、D_R1）：実験のプロセスの取り出し（関数の名前、引数、読み書きした関数、読み書きしたファイル、呼び出しのプロセスと順番、プロセスの親子と起動・終了の順番）の値は、OS レベルで観測され、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := Recorded record.artifact .osLevel (record.calls, record.processes, record.folderOperations)
/-- artifact からの読み取り条件（公理、D_R2）：AIRAS のパーサーは、artifact の決められた場所から記録された値を読み、機械的に Lean に渡す。 -/
abbrev passedToLean (record : Record) : Prop := PassedToLean record.artifact (record.calls, record.processes, record.folderOperations)
/-- コードの条件（Lean、D_R3）：Lean に渡された出力の書き込みの関数の並びは、宣言した関数の並びと一致する。 -/
abbrev outputWritersMatch (record : Record) (F : DeclaredExtract) : Prop := FolderUse.functionsMatch record "write" F.outputWrites
/-- コードの条件（Lean、D_R3）：（数を宣言した場合）どの関数でも、Lean に渡された出力の書き込みのファイルの数は、宣言した数と一致する。 -/
abbrev outputWriteCountsMatch (record : Record) (F : DeclaredExtract) : Prop := FolderUse.countsMatch record "write" F.outputWrites
/-- コードの条件（Lean、D_R4）：（上限を宣言した場合）どの関数でも、Lean に渡された出力の書き込みのファイルの数は、宣言した上限以下である。 -/
abbrev outputWriteCountsWithinLimit (record : Record) (F : DeclaredExtract) : Prop := FolderUse.countsWithinLimit record "write" F.outputWrites
/-- コードの条件（Lean、D_R3）：Lean に渡されたレスポンスの読み込みの関数の並びは、宣言した関数の並びと一致する。 -/
abbrev responseReadersMatch (record : Record) (F : DeclaredExtract) : Prop := FolderUse.functionsMatch record "read" F.responseReads
/-- コードの条件（Lean、D_R3）：（数を宣言した場合）どの関数でも、Lean に渡されたレスポンスの読み込みのファイルの数は、宣言した数と一致する。 -/
abbrev responseReadCountsMatch (record : Record) (F : DeclaredExtract) : Prop := FolderUse.countsMatch record "read" F.responseReads
/-- コードの条件（Lean、D_R4）：（上限を宣言した場合）どの関数でも、Lean に渡されたレスポンスの読み込みのファイルの数は、宣言した上限以下である。 -/
abbrev responseReadCountsWithinLimit (record : Record) (F : DeclaredExtract) : Prop :=
  FolderUse.countsWithinLimit record "read" F.responseReads
/-- 入力と出力の条件（Lean、D_R4）：どの i でも、出力 Oᵢ は、レスポンス Aᵢ を読んだ関数 F の呼び出しが書き込んだ出力の集まりに含まれる。 -/
abbrev callsMap (record : Record) (A : List ObservedValue) (F : DeclaredExtract) (O : List ObservedValue) : Prop :=
  ForEachIndex A O fun a o => AtMost ({o} : Multiset ObservedValue)
    ((record.callsWhere F.function.name fun c => a ∈ c.inputs).flatMap (·.writes))
/-- 入力と出力の条件（Lean、D_R3）：Lean に渡された、関数 F の取り出しの出力は、出力 O と一致する。 -/
abbrev outputsMatch (record : Record) (F : DeclaredExtract) (O : List ObservedValue) : Prop :=
  Matches ((record.extractionChecks.find? (·.function == F.function.name)).map (·.outputs)) (some O)
/-- 入力と出力の条件（Lean、D_R4）：出力 O の値は、Lean に渡された、関数 F に渡されたものの文だけから成る出力の集まり（空の出力を含む）に含まれる。 -/
abbrev fromInputs (record : Record) (F : DeclaredExtract) (O : List ObservedValue) : Prop :=
  ∀ k ∈ (record.extractionChecks.find? (·.function == F.function.name)).toList,
    AtMost O.toFinset (O.filter (·.isEmpty) ++ k.fromInputs).toFinset
/-- チェリーピックの条件（Lean、D_R3）：（数を宣言した場合）Lean に渡された取り出しの出力の数は、取り出せなかったものも含めて、宣言した数と一致する。 -/
abbrev outputCountMatches (F : DeclaredExtract) (O : List ObservedValue) : Prop := ∀ n ∈ F.outputCount.exactly?.toList, Matches O.length n
/-- チェリーピックの条件（Lean、D_R4）：（上限を宣言した場合）Lean に渡された取り出しの出力の数は、取り出せなかったものも含めて、宣言した上限以下である。 -/
abbrev outputCountWithinLimit (F : DeclaredExtract) (O : List ObservedValue) : Prop := ∀ n ∈ F.outputCount.atMost?.toList, AtMost O.length n
end ExtractsOutputs

/-! ### 定義 -/
/-- LLM のレスポンス A から、関数 F で、出力 O を取り出す。 -/
abbrev ExtractsOutputs (record : Record) (A : List ObservedValue) (F : DeclaredExtract) (O : List ObservedValue) : Prop :=
  CommitCondition record ∧ ExtractsOutputs.recorded record
  ∧ ArgumentsRead record F.function.name ∧ DigestMatches record ∧ ExtractsOutputs.passedToLean record
  ∧ Specification.complete record F.function.specification ∧ Specification.codeAtLocation record F.function.specification
  ∧ Specification.typesCorrespond record F.function.specification ∧ Specification.rangesMatch record F.function.specification
  ∧ Specification.configurationInCode record F.function.specification ∧ Specification.callsInConfiguration record F.function.specification
  ∧ Specification.failuresReported record F.function.specification ∧ Specification.sideEffectsDeclared record F.function.specification
  ∧ Specification.judgedPass record F.function.specification
  ∧ ExtractsOutputs.outputWritersMatch record F ∧ ExtractsOutputs.outputWriteCountsMatch record F
  ∧ ExtractsOutputs.outputWriteCountsWithinLimit record F
  ∧ ExtractsOutputs.responseReadersMatch record F ∧ ExtractsOutputs.responseReadCountsMatch record F
  ∧ ExtractsOutputs.responseReadCountsWithinLimit record F
  ∧ CallsInSeries record F.function.name ∧ CallsWithinSeriesLimit record F.function.name F.perSeriesLimit
  ∧ ExtractsOutputs.callsMap record A F O ∧ FromEarlierInSeries record F.function.name A
  ∧ ExtractsOutputs.outputsMatch record F O ∧ ExtractsOutputs.fromInputs record F O
  ∧ ExtractsOutputs.outputCountMatches F O ∧ ExtractsOutputs.outputCountWithinLimit F O

/-! ## 出力の後処理 -/

/-! ### 信頼性条件の定義 -/
namespace Postprocesses
/-- artifact への記録条件（公理、D_R1）：実験のプロセスの後処理（関数の名前、引数、渡された出力、渡されたデータ、返した出力、渡されたシード、使われた乱数生成器の名前、呼び出しのプロセスと順番、プロセスの親子と起動・終了の順番）の値は、OS レベルで観測され、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := Recorded record.artifact .osLevel (record.calls, record.processes)
/-- artifact からの読み取り条件（公理、D_R2）：AIRAS のパーサーは、artifact の決められた場所から記録された値を読み、機械的に Lean に渡す。 -/
abbrev passedToLean (record : Record) : Prop := PassedToLean record.artifact (record.calls, record.processes)
/-- コードの条件（Lean、D_R3）：（数を宣言した場合）Lean に渡された後処理の呼び出しの数は、宣言した数と一致する。 -/
abbrev callCountMatches (record : Record) (F : DeclaredPostprocess) : Prop :=
  ∀ n ∈ F.callCount.exactly?.toList, Matches (record.callsOf F.function.name).length n
/-- コードの条件（Lean、D_R4）：（上限を宣言した場合）Lean に渡された後処理の呼び出しの数は、宣言した上限以下である。 -/
abbrev callCountWithinLimit (record : Record) (F : DeclaredPostprocess) : Prop :=
  ∀ n ∈ F.callCount.atMost?.toList, AtMost (record.callsOf F.function.name).length n
/-- コードの条件（Lean、D_R4）：関数 F のどの呼び出しでも、宣言した引数は、Lean に渡された引数の集まりに含まれる。 -/
abbrev functionMatches (record : Record) (F : DeclaredPostprocess) : Prop := SettingsMatch record F.function
/-- 入力と出力の条件（Lean、D_R4）：どの i でも、出力 Oᵢ は、出力 Ŷᵢ とデータ Dᵢ を受け取った関数 F の呼び出しの戻り値の集まりに含まれる。 -/
abbrev callMaps (record : Record) (Yhat D : List (List ObservedValue)) (F : DeclaredPostprocess) (O : List (List ObservedValue)) : Prop :=
  ForEachIndex₃ Yhat D O fun y d o => AtMost ({o} : Multiset (List ObservedValue))
    ((record.callsWhere F.function.name fun c => (∀ v ∈ y, v ∈ c.inputs) ∧ ∀ v ∈ d, v ∈ c.inputs).map (·.returned))
/-- リーク防止の条件（Lean、D_R4）：関数 F のどの呼び出しでも、Lean に渡された、渡されたものの集まりは、どれか 1 つの出力 Ŷᵢ とデータ Dᵢ を合わせた集まりに含まれる。 -/
abbrev onlyOutputs (record : Record) (Yhat D : List (List ObservedValue)) (F : DeclaredPostprocess) : Prop :=
  ∀ c ∈ record.callsOf F.function.name, ∃ p ∈ Yhat.zip D, AtMost c.inputs.toFinset (p.1 ++ p.2).toFinset
end Postprocesses

/-! ### 定義 -/
/-- 出力 Ŷ（推論の予測値や、LLM から取り出した出力）を、データ D を使い、関数 F で後処理し、出力 O を得る（データを使わない後処理では、Dᵢ は空）。 -/
abbrev Postprocesses (record : Record) (Yhat D : List (List ObservedValue)) (F : DeclaredPostprocess) (O : List (List ObservedValue)) : Prop :=
  CommitCondition record ∧ Postprocesses.recorded record
  ∧ ArgumentsRead record F.function.name ∧ DigestMatches record ∧ Postprocesses.passedToLean record
  ∧ Specification.complete record F.function.specification ∧ Specification.codeAtLocation record F.function.specification
  ∧ Specification.typesCorrespond record F.function.specification ∧ Specification.rangesMatch record F.function.specification
  ∧ Specification.configurationInCode record F.function.specification ∧ Specification.callsInConfiguration record F.function.specification
  ∧ Specification.failuresReported record F.function.specification ∧ Specification.sideEffectsDeclared record F.function.specification
  ∧ Specification.judgedPass record F.function.specification
  ∧ Postprocesses.callCountMatches record F ∧ Postprocesses.callCountWithinLimit record F
  ∧ CallsInSeries record F.function.name ∧ CallsWithinSeriesLimit record F.function.name F.perSeriesLimit
  ∧ Postprocesses.functionMatches record F
  ∧ Postprocesses.callMaps record Yhat D F O ∧ FromEarlierInSeries record F.function.name (Yhat ++ D).flatten
  ∧ Postprocesses.onlyOutputs record Yhat D F
  ∧ SeedMatches record F.function.name F.seed ∧ GeneratorMatches record F.function.name F.generator

/-! ## 評価指標の計算 -/

/-! ### 信頼性条件の定義 -/
namespace ComputesMetric
/-- artifact への記録条件（公理、D_R1）：実験のプロセスの評価指標（関数の名前、引数（設定値）、渡された予測値、渡された目的変数、返した値、読み書きした関数、読み書きしたファイル）の値は、OS レベルで観測され、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := Recorded record.artifact .osLevel (record.calls, record.fileWriters)
/-- artifact への記録条件（GitHub、D_R3）：artifact の宣言した出力の名前の値の並びは、評価指標の関数が返した値 V の並びと一致する。 -/
abbrev valuesOutput (record : Record) (F : DeclaredEvaluate) (V : List ObservedValue) : Prop :=
  Matches (List.lookup F.output record.outputs) (some (V.filterMap (·.number)))
/-- artifact からの読み取り条件（公理、D_R2）：AIRAS のパーサーは、artifact の決められた場所から記録された値を読み、機械的に Lean に渡す。 -/
abbrev passedToLean (record : Record) : Prop :=
  PassedToLean record.artifact (record.calls, record.fileWriters, record.outputs, record.outputFlags)
/-- コードの条件（Lean、D_R4）：関数 F のどの呼び出しでも、宣言した引数（設定値）は、Lean に渡された引数（設定値）の集まりに含まれる。 -/
abbrev functionMatches (record : Record) (F : DeclaredEvaluate) : Prop := SettingsMatch record F.function
/-- 入力と出力の条件（Lean、D_R4）：どの i でも、値 Vᵢ は、予測値 Ŷᵢ と正解 Yᵢ を受け取った関数 F の呼び出しの戻り値の集まりに含まれる。 -/
abbrev callsMap (record : Record) (Yhat Y : List ObservedValue) (F : DeclaredEvaluate) (V : List ObservedValue) : Prop :=
  ForEachIndex₃ Yhat Y V fun y a v => AtMost ({v} : Multiset ObservedValue)
    ((record.callsWhere F.function.name fun c => y ∈ c.inputs ∧ a ∈ c.inputs).flatMap (·.returned))
/-- 入力と出力の条件（Lean、D_R4）：どの i でも、正解 Yᵢ は、予測値 Ŷᵢ を受け取った関数 F の呼び出しの入力の集まりに含まれる。 -/
abbrev rowsAligned (record : Record) (Yhat Y : List ObservedValue) (F : DeclaredEvaluate) : Prop :=
  ForEachIndex Yhat Y fun y a => AtMost ({a} : Multiset ObservedValue)
    ((record.callsWhere F.function.name fun c => y ∈ c.inputs).flatMap (·.inputs))
/-- チェリーピックの条件（Lean、D_R3）：Lean に渡された artifact の失敗の印の数は、値 V の数と一致する。 -/
abbrev flagCountMatches (record : Record) (F : DeclaredEvaluate) (V : List ObservedValue) : Prop :=
  Matches ((List.lookup F.flagOutput record.outputFlags).map List.length) (some V.length)
/-- チェリーピックの条件（Lean、D_R3）：評価指標を計算できなかったどの出力でも、値 Vᵢ は、宣言した値と一致する。 -/
abbrev failedValueMatches (record : Record) (F : DeclaredEvaluate) (V : List ObservedValue) : Prop :=
  ∀ flags ∈ (List.lookup F.flagOutput record.outputFlags).toList, ∀ p ∈ V.zip flags, p.2 = false → Matches p.1.number (some F.failedValue)
/-- チェリーピックの条件（Lean、D_R4）：予測値 Ŷ のうち、空のものの数は、Lean に渡された、評価指標を計算できなかった出力の数以下である。 -/
abbrev emptyPredictionsFailed (record : Record) (Yhat : List ObservedValue) (F : DeclaredEvaluate) : Prop :=
  ∀ flags ∈ (List.lookup F.flagOutput record.outputFlags).toList, AtMost (Yhat.countP ObservedValue.isEmpty) (flags.count false)
/-- artifact への記録条件（Lean、D_R3）：Lean に渡された実験の出力の書き込みの関数は、宣言した関数と一致する。 -/
abbrev outputWritersMatch (record : Record) (F : DeclaredEvaluate) : Prop :=
  Matches (List.lookup F.outputFile record.fileWriters) (some F.outputWriters)
end ComputesMetric

/-! ### 定義 -/
/-- 予測値 Ŷ と正解 Y から、関数 F で評価指標を計算し、値 V を得る。 -/
abbrev ComputesMetric (record : Record) (Yhat Y : List ObservedValue) (F : DeclaredEvaluate) (V : List ObservedValue) : Prop :=
  CommitCondition record ∧ ComputesMetric.recorded record ∧ ComputesMetric.valuesOutput record F V
  ∧ ArgumentsRead record F.function.name ∧ DigestMatches record ∧ ComputesMetric.passedToLean record
  ∧ Specification.complete record F.function.specification ∧ Specification.codeAtLocation record F.function.specification
  ∧ Specification.typesCorrespond record F.function.specification ∧ Specification.rangesMatch record F.function.specification
  ∧ Specification.configurationInCode record F.function.specification ∧ Specification.callsInConfiguration record F.function.specification
  ∧ Specification.failuresReported record F.function.specification ∧ Specification.sideEffectsDeclared record F.function.specification
  ∧ Specification.judgedPass record F.function.specification
  ∧ ComputesMetric.functionMatches record F ∧ ComputesMetric.callsMap record Yhat Y F V ∧ ComputesMetric.rowsAligned record Yhat Y F
  ∧ ComputesMetric.flagCountMatches record F V ∧ ComputesMetric.failedValueMatches record F V
  ∧ ComputesMetric.emptyPredictionsFailed record Yhat F ∧ ComputesMetric.outputWritersMatch record F

/-! ## 集計 -/

/-! ### 信頼性条件の定義 -/
namespace Aggregates
/-- artifact への記録条件（公理、D_R1）：実験のプロセスの集計（関数の名前、引数（設定値）、渡された値、返した値、読み書きした関数、読み書きしたファイル）の値は、OS レベルで観測され、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := Recorded record.artifact .osLevel (record.calls, record.fileWriters)
/-- artifact への記録条件（GitHub、D_R3）：artifact の宣言した出力の名前の値は、集計の関数が返した値 G₁, …, Gₙ の並びと一致する。 -/
abbrev valueOutput (record : Record) (F : DeclaredAggregate) (G : List ObservedValue) : Prop :=
  Matches (List.lookup F.output record.outputs) (some (G.filterMap (·.number)))
/-- artifact からの読み取り条件（公理、D_R2）：AIRAS のパーサーは、artifact の決められた場所から記録された値を読み、機械的に Lean に渡す。 -/
abbrev passedToLean (record : Record) : Prop := PassedToLean record.artifact (record.calls, record.fileWriters, record.outputs)
/-- コードの条件（Lean、D_R4）：関数 F のどの呼び出しでも、宣言した引数（設定値）は、Lean に渡された引数（設定値）の集まりに含まれる。 -/
abbrev functionMatches (record : Record) (F : DeclaredAggregate) : Prop := SettingsMatch record F.function
/-- コードの条件（Lean、D_R3）：どの i でも、Lean に渡された入力の値 Vᵢ と集計の出力の値 Gᵢ が数かどうかは、true と一致する。 -/
abbrev valuesAreNumbers (V : List (List ObservedValue)) (G : List ObservedValue) : Prop :=
  ForEachIndex V G fun vs g => Matches (vs.all (·.number.isSome), g.number.isSome) (true, true)
/-- コードの条件（Lean、D_R4）：どの i でも、Lean に渡された集計の出力の値 Gᵢ と、入力の値 Vᵢ から宣言した方法で計算した値との差は、宣言した幅以下である。 -/
abbrev computedAsDeclared (V : List (List ObservedValue)) (F : DeclaredAggregate) (G : List ObservedValue) : Prop :=
  ForEachIndex V G fun vs g => ∀ x ∈ g.number.toList, AtMost |x - F.compute (vs.filterMap (·.number))| F.tolerance
/-- 入力と出力の条件（Lean、D_R4）：どの i でも、集計値 Gᵢ は、値の集まり Vᵢ を受け取った関数 F の呼び出しの戻り値の集まりに含まれる。 -/
abbrev callMaps (record : Record) (V : List (List ObservedValue)) (F : DeclaredAggregate) (G : List ObservedValue) : Prop :=
  ForEachIndex V G fun vs g => AtMost ({g} : Multiset ObservedValue)
    ((record.callsWhere F.function.name fun c => ∀ v ∈ vs, v ∈ c.inputs).flatMap (·.returned))
/-- チェリーピックの条件（GitHub、Agentのログを検証する、D_R3）：Lean に渡された、評価指標の値がそのまま集計に渡された本番の run の数は、失敗したものも含めて、Lean に渡された本番の run の数と一致する。 -/
abbrev runValuesPassed (record : Record) (F : DeclaredAggregate) : Prop :=
  Matches (List.lookup F.function.name record.runValueChecks) (some record.experimentRunCount)
/-- チェリーピックの条件（Lean、D_R3）：Lean に渡された本番の run の数は、失敗した run も含めて、宣言した数と一致する。 -/
abbrev runCountMatches (record : Record) (F : DeclaredAggregate) : Prop := Matches record.experimentRunCount F.runCount
/-- artifact への記録条件（Lean、D_R3）：Lean に渡された実験の出力の書き込みの関数は、宣言した関数と一致する。 -/
abbrev outputWritersMatch (record : Record) (F : DeclaredAggregate) : Prop :=
  Matches (List.lookup F.outputFile record.fileWriters) (some F.outputWriters)
end Aggregates

/-! ### 定義 -/
/-- 評価指標の値の集まり V を、関数 F で集計し、集計値 G を得る。 -/
abbrev Aggregates (record : Record) (V : List (List ObservedValue)) (F : DeclaredAggregate) (G : List ObservedValue) : Prop :=
  CommitCondition record ∧ Aggregates.recorded record ∧ Aggregates.valueOutput record F G
  ∧ ArgumentsRead record F.function.name ∧ DigestMatches record ∧ Aggregates.passedToLean record
  ∧ Specification.complete record F.function.specification ∧ Specification.codeAtLocation record F.function.specification
  ∧ Specification.typesCorrespond record F.function.specification ∧ Specification.rangesMatch record F.function.specification
  ∧ Specification.configurationInCode record F.function.specification ∧ Specification.callsInConfiguration record F.function.specification
  ∧ Specification.failuresReported record F.function.specification ∧ Specification.sideEffectsDeclared record F.function.specification
  ∧ Specification.judgedPass record F.function.specification
  ∧ Aggregates.functionMatches record F ∧ Aggregates.valuesAreNumbers V G ∧ Aggregates.computedAsDeclared V F G
  ∧ Aggregates.callMaps record V F G
  ∧ Aggregates.runValuesPassed record F ∧ Aggregates.runCountMatches record F ∧ Aggregates.outputWritersMatch record F

/-! ## 統計的評価 -/

/-! ### 信頼性条件の定義 -/
namespace EvaluatesStatistically
/-- artifact への記録条件（公理、D_R1）：実験のプロセスの統計的評価（関数の名前、引数（設定値）、渡された値、返した値）の値は、OS レベルで観測され、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := Recorded record.artifact .osLevel record.calls
/-- artifact からの読み取り条件（公理、D_R2）：AIRAS のパーサーは、artifact の決められた場所から記録された値を読み、機械的に Lean に渡す。 -/
abbrev passedToLean (record : Record) : Prop := PassedToLean record.artifact record.calls
/-- コードの条件（Lean、D_R4）：関数 F のどの呼び出しでも、宣言した引数（設定値）は、Lean に渡された引数（設定値）の集まりに含まれる。 -/
abbrev functionMatches (record : Record) (F : DeclaredStatisticalEvaluation) : Prop := SettingsMatch record F.function
/-- 入力と出力の条件（Lean、D_R4）：どの i でも、結果 Bᵢ は、値の集まり Vᵢ を受け取った関数 F の呼び出しの戻り値の集まりに含まれる。 -/
abbrev callMaps (record : Record) (V : List (List ObservedValue)) (F : DeclaredStatisticalEvaluation) (B : List ObservedValue) : Prop :=
  ForEachIndex V B fun vs b => AtMost ({b} : Multiset ObservedValue)
    ((record.callsWhere F.function.name fun c => ∀ v ∈ vs, v ∈ c.inputs).flatMap (·.returned))
/-- チェリーピックの条件（GitHub、Agentのログを検証する、D_R3）：Lean に渡された、評価指標の値がそのまま統計的評価に渡された本番の run の数は、失敗したものも含めて、Lean に渡された本番の run の数と一致する。 -/
abbrev runValuesPassed (record : Record) (F : DeclaredStatisticalEvaluation) : Prop :=
  Matches (List.lookup F.function.name record.runValueChecks) (some record.experimentRunCount)
/-- チェリーピックの条件（selective inference 検証器、D_R3）：（複数の候補から選んだ後に検定する場合）Lean に渡された、selective inference 検証器の「選択を条件付けて補正している」の判定は、true と一致する。 -/
abbrev selectionCorrected (record : Record) (F : DeclaredStatisticalEvaluation) : Prop :=
  F.candidateCount.isSome = true → Matches ((record.selectiveChecks.find? (·.function == F.function.name)).map (·.corrected)) (some true)
end EvaluatesStatistically

/-! ### 定義 -/
/-- 評価指標の値の集まり V を、関数 F で統計的に評価し、結果 B を得る。 -/
abbrev EvaluatesStatistically (record : Record) (V : List (List ObservedValue)) (F : DeclaredStatisticalEvaluation) (B : List ObservedValue) : Prop :=
  CommitCondition record ∧ EvaluatesStatistically.recorded record
  ∧ ArgumentsRead record F.function.name ∧ DigestMatches record ∧ EvaluatesStatistically.passedToLean record
  ∧ Specification.complete record F.function.specification ∧ Specification.codeAtLocation record F.function.specification
  ∧ Specification.typesCorrespond record F.function.specification ∧ Specification.rangesMatch record F.function.specification
  ∧ Specification.configurationInCode record F.function.specification ∧ Specification.callsInConfiguration record F.function.specification
  ∧ Specification.failuresReported record F.function.specification ∧ Specification.sideEffectsDeclared record F.function.specification
  ∧ Specification.judgedPass record F.function.specification
  ∧ EvaluatesStatistically.functionMatches record F ∧ EvaluatesStatistically.callMaps record V F B
  ∧ EvaluatesStatistically.runValuesPassed record F ∧ EvaluatesStatistically.selectionCorrected record F

/-! ## 文献の取得 -/

/-! ### 信頼性条件の定義 -/
namespace RetrievesLiterature
/-- artifact への記録条件（公理、D_R1）：検索の MCP ツールが受けた値と返した値（MCP ツールの名前、検索の語、返した文献）は、agent の実行環境の hook で観測され、GitHub の agent のログに記録される。 -/
abbrev searchRecorded (record : Record) : Prop := Recorded record.agentLog .agentHook record.agentLog.searchResults
/-- artifact への記録条件（公理、D_R1）：実験の前に取得した文献のファイル（識別子と版、ファイルのチェックサム）の値は、プロセスの外で観測され、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := Recorded record.artifact .outsideProcess record.literatureDownloads
/-- artifact からの読み取り条件（公理、D_R2）：AIRAS のパーサーは、artifact の決められた場所から記録された値を読み、機械的に Lean に渡す。 -/
abbrev passedToLean (record : Record) : Prop := PassedToLean record.artifact record.literatureDownloads
/-- 宣言一致の条件（Lean、D_R4）：宣言した識別子と版は、Lean に渡された識別子と版の集まりに含まれる。 -/
abbrev sourceMatches (record : Record) (L : DeclaredLiterature) : Prop :=
  AtMost ({L.source} : Multiset String) (record.literatureDownloads.map (·.source))
/-- 宣言一致の条件（Lean、D_R3）：宣言した文献のどのダウンロードでも、Lean に渡された文献のファイルのチェックサムは、宣言したチェックサムと一致する。 -/
abbrev checksumMatches (record : Record) (L : DeclaredLiterature) : Prop :=
  ∀ d ∈ record.literatureDownloads, d.source = L.source → Matches d.checksum L.checksum
/-- チェリーピックの条件（Agentのログを検証する（ログの改変の検知）、D_R3）：Lean に渡された、ログの改変の検知の数は、どれも 0 と一致する。 -/
abbrev logIntact (record : Record) : Prop := AgentLogIntact record
/-- チェリーピックの条件（Agentのログを検証する（検索の結果との照合）、D_R4）：（利用者が文献を渡していない場合）宣言した、使う文献は、Lean に渡された、agent のログにある検索の MCP ツールの結果の集まりに含まれる。 -/
abbrev inSearchResults (record : Record) (L : DeclaredLiterature) : Prop :=
  L.givenByUser = false → AtMost ({L.source} : Multiset String) record.agentLog.searchResults
/-- チェリーピックの条件（Agentのログを検証する（ブラックリストとの照合、ログの改変の検知）、D_R3）：Lean に渡された、agent が検索の MCP ツールを通さずに文献を取得した回数は、0 と一致する。 -/
abbrev noRetrievalOutsideSearch (record : Record) : Prop := Matches record.agentLog.retrievalsOutsideSearch 0
/-- チェリーピックの条件（Agentのログを検証する（利用者の発言との照合）、D_R4）：（利用者が文献を渡した場合）宣言した、使う文献（識別子と版）は、Lean に渡された、agent のログにある利用者の発言の URL の集まりに含まれる。 -/
abbrev userGiven (record : Record) (L : DeclaredLiterature) : Prop :=
  L.givenByUser = true → AtMost ({L.source} : Multiset String) record.agentLog.userUrls
end RetrievesLiterature

/-! ### 定義 -/
/-- AIRAS の検索の MCP ツールから、文献 L を取得する。 -/
abbrev RetrievesLiterature (record : Record) (L : DeclaredLiterature) : Prop :=
  CommitCondition record ∧ RetrievesLiterature.searchRecorded record ∧ RetrievesLiterature.recorded record
  ∧ DigestMatches record ∧ RetrievesLiterature.passedToLean record
  ∧ RetrievesLiterature.sourceMatches record L ∧ RetrievesLiterature.checksumMatches record L
  ∧ RetrievesLiterature.logIntact record ∧ RetrievesLiterature.inSearchResults record L
  ∧ RetrievesLiterature.noRetrievalOutsideSearch record ∧ RetrievesLiterature.userGiven record L

/-! ## 文献の参照 -/

/-! ### 信頼性条件の定義 -/
namespace RefersToEntry
/-- 文献の条件（Lean、D_R3）：宣言した場所について Lean に渡された記載は、宣言した記載と一致する（表の欄、引用した文）。 -/
abbrev contentMatches (record : Record) (L : DeclaredLiterature) (Q : DeclaredEntry) : Prop :=
  Matches ((record.literatureEntryOf L.source Q.location).map (·.content)) (some Q.content)
/-- 文献の条件（Lean、D_R3）：（表の場合）Lean に渡された表の行と列の見出しは、宣言した意味（対象、指標、条件）と一致する。 -/
abbrev headersMatch (record : Record) (L : DeclaredLiterature) (Q : DeclaredEntry) : Prop :=
  Q.kind = EntryKind.table → Matches ((record.literatureEntryOf L.source Q.location).map (·.headers)) (some Q.meaning)
/-- 文献の条件（LLM as a judge、D_R3）：（本文の文の場合）Lean に渡された、LLM as a judge の「引用した文は、宣言した意味を支えている」の判定は、pass と一致する。 -/
abbrev sentenceSupportsMeaning (record : Record) (Q : DeclaredEntry) : Prop :=
  Q.kind = EntryKind.sentence → Matches ((record.literatureJudgementOf Q.location "meaning").map (·.verdict)) (some "pass")
/-- 文献の条件（なし（公理に置く））：（図の場合）図から読んだ値は、宣言した記載と一致する。 -/
abbrev figureRead (Q : DeclaredEntry) : Prop := Q.kind = EntryKind.figure → FigureValueRead Q.location Q.content
end RefersToEntry

/-! ### 定義 -/
/-- 文献 L の記載 Q を参照する。 -/
abbrev RefersToEntry (record : Record) (L : DeclaredLiterature) (Q : DeclaredEntry) : Prop :=
  CommitCondition record ∧ RefersToEntry.contentMatches record L Q ∧ RefersToEntry.headersMatch record L Q
  ∧ RefersToEntry.sentenceSupportsMeaning record Q ∧ RefersToEntry.figureRead Q

/-! ## 文献の利用 -/

/-! ### 信頼性条件の定義 -/
namespace UsesEntry
/-- 文献の条件（Lean、D_R3）：（比べる数の場合）Lean に渡された、この研究のデータ、評価器、指標のうち、文献がその数を出したときのものと違う項目の集まりは、空の集まりと一致する。 -/
abbrev comparisonBasisMatches (record : Record) (Q : DeclaredEntry) (U : DeclaredUse) : Prop :=
  U.purpose = Purpose.comparison → Matches ((record.literatureComparisonOf Q.location "comparison").map (·.differingItems)) (some [])
/-- 文献の条件（Lean、D_R3）：（データセット、コードの出典の場合）Lean に渡された、取得元とチェックサム（commit）のうち、文献が示すものと違う項目の集まりは、空の集まりと一致する。 -/
abbrev sourceMatches (record : Record) (Q : DeclaredEntry) (U : DeclaredUse) : Prop :=
  U.purpose = Purpose.source → Matches ((record.literatureComparisonOf Q.location "source").map (·.differingItems)) (some [])
/-- 文献の条件（Lean、D_R3）：（設定値の出典の場合）宣言した設定値は、文献が示す値と一致する。 -/
abbrev settingMatches (Q : DeclaredEntry) (U : DeclaredUse) : Prop := U.purpose = Purpose.setting → Matches U.value Q.content
/-- 文献の条件（形式化の忠実性検証（LLM as a judge）、D_R3）：（指標や手法の定義の場合）Lean に渡された、LLM as a judge の「実験コードは、文献が示す定義のとおりに書かれている」の判定は、pass と一致する。 -/
abbrev definitionFollowed (record : Record) (Q : DeclaredEntry) (U : DeclaredUse) : Prop :=
  U.purpose = Purpose.definition → Matches ((record.literatureJudgementOf Q.location "definition").map (·.verdict)) (some "pass")
/-- 文献の条件（LLM as a judge、D_R3）：（主張の根拠の場合）Lean に渡された、LLM as a judge の「引用した文は、論文の主張を支えている」の判定は、pass と一致する。 -/
abbrev claimSupported (record : Record) (Q : DeclaredEntry) (U : DeclaredUse) : Prop :=
  U.purpose = Purpose.claim → Matches ((record.literatureJudgementOf Q.location "claim").map (·.verdict)) (some "pass")
/-- 文献の条件（Lean、D_R4）：（引用する研究との違いを言う場合）Lean に渡された、宣言の比較があり、この研究の宣言と引用する研究の宣言で違う項目の集まりは、宣言した違いの項目の集まりに含まれる。 -/
abbrev declarationsDifferOnly (record : Record) (Q : DeclaredEntry) (U : DeclaredUse) : Prop :=
  U.purpose = Purpose.difference → ∃ k ∈ (record.literatureComparisonOf Q.location "declaration").toList,
    AtMost k.differingItems.toFinset U.differences.toFinset
/-- 文献の条件（Lean、D_R4）：（引用する研究との違いを言う場合）Lean に渡された、実験コードの比較があり、この研究の実験コードと引用する研究の実験コードで違う項目の集まりは、宣言した違いの項目の集まりに含まれる。 -/
abbrev codeDiffersOnly (record : Record) (Q : DeclaredEntry) (U : DeclaredUse) : Prop :=
  U.purpose = Purpose.difference → ∃ k ∈ (record.literatureComparisonOf Q.location "code").toList,
    AtMost k.differingItems.toFinset U.differences.toFinset
end UsesEntry

/-! ### 定義 -/
/-- 参照した記載 Q を、用途 U に使う。 -/
abbrev UsesEntry (record : Record) (Q : DeclaredEntry) (U : DeclaredUse) : Prop :=
  CommitCondition record ∧ UsesEntry.comparisonBasisMatches record Q U ∧ UsesEntry.sourceMatches record Q U
  ∧ UsesEntry.settingMatches Q U ∧ UsesEntry.definitionFollowed record Q U ∧ UsesEntry.claimSupported record Q U
  ∧ UsesEntry.declarationsDifferOnly record Q U ∧ UsesEntry.codeDiffersOnly record Q U

/-! ## 論文の作成 -/

/-! ### 信頼性条件の定義 -/
namespace WritesPaper
/-- artifact への記録条件（GitHub、D_R3）：Lean に渡された、論文のソース、判定の結果を置いた commit、ソースがビルドした commit と同じかどうかは、宣言した論文のソース、判定の結果の commit、true と一致する（論文の PDF は、判定の結果を置いた commit 以降で判定の結果を変えていない commit から workflow がビルドしたものである）。 -/
abbrev builtFromJudgedCommit (record : Record) (J : JudgedTargetClaims) (W : DeclaredPaper) : Prop :=
  Matches (record.paperCheck.source, record.paperCheck.judgedCommit, record.paperCheck.sourceMatchesBuildCommit) (W.source, J.commit, true)
/-- 工程間の一致の条件（Lean、D_R4）：Lean に渡された論文の文の数は、1 以上である。 -/
abbrev hasSentences (record : Record) : Prop := AtMost 1 record.paperCheck.sentences.length
/-- 工程間の一致の条件（Lean、D_R3）：Lean に渡された、ツリーの節（T か C）を指さない論文の文の集まりは、空の集まりと一致する。 -/
abbrev sentencesPointToNodes (record : Record) : Prop := Matches record.paperCheck.unpointedSentences []
/-- 工程間の一致の条件（Lean、D_R3）：Lean に渡された、論文に埋め込まれた値のチェックサムは、判定の値のファイルの値のチェックサムと一致する。 -/
abbrev embeddedValuesMatch (record : Record) : Prop :=
  Matches record.paperCheck.embeddedValueChecksums record.paperCheck.judgedValueChecksums
/-- 工程間の一致の条件（Lean、D_R3）：Lean に渡された、論文の宣言の値のうち、文が指す節の下の C が使う宣言のものでない値の集まりは、空の集まりと一致する。 -/
abbrev declaredValuesBound (record : Record) : Prop := Matches record.paperCheck.unboundDeclaredValues []
/-- 工程間の一致の条件（Lean、D_R3）：Lean に渡された、本文に埋め込み以外で書かれた数の集まりは、空の集まりと一致する。 -/
abbrev noWrittenNumbers (record : Record) : Prop := Matches record.paperCheck.writtenNumbers []
/-- 工程間の一致の条件（LLM as a judge、D_R3）：論文のどの文でも、Lean に渡された、LLM as a judge の「文が指す節の意味のとおりに書かれている」の判定は、pass と一致する。 -/
abbrev judgedPass (record : Record) : Prop :=
  ∀ s ∈ record.paperCheck.sentences, Matches ((record.paperJudgements.find? (·.sentence == s.1)).map (·.verdict)) (some "pass")
/-- チェリーピックの条件（Lean、D_R4）：宣言したメインの主張は、Lean に渡された、論文の文が指す節の集まりに含まれる。 -/
abbrev mainClaimStated (record : Record) (W : DeclaredPaper) : Prop :=
  AtMost ({W.mainClaim} : Multiset String) (record.paperCheck.sentences.map (·.2))
/-- チェリーピックの条件（Lean、D_R4）：偽の節を指すどの文も、Lean に渡された、否定の形で書かれた文の集まりに含まれる。 -/
abbrev falseNodesNegated (record : Record) : Prop :=
  ∀ s ∈ record.paperCheck.sentences, s.2 ∈ record.paperCheck.falseNodes →
    AtMost ({s.1} : Multiset String) record.paperCheck.negatedSentences
/-- チェリーピックの条件（GitHub、D_R3）：Lean に渡された、main の書き換え（force push と削除）の回数は、0 と一致する。 -/
abbrev mainNotRewritten (record : Record) : Prop := Matches record.paperCheck.mainRewriteCount 0
end WritesPaper

/-! ### 定義 -/
/-- 判定の結果 J（ターゲット主張の Lean の式、値、判定）から、論文 W を作る。 -/
abbrev WritesPaper (record : Record) (J : JudgedTargetClaims) (W : DeclaredPaper) : Prop :=
  CommitCondition record ∧ WritesPaper.builtFromJudgedCommit record J W
  ∧ WritesPaper.hasSentences record ∧ WritesPaper.sentencesPointToNodes record
  ∧ WritesPaper.embeddedValuesMatch record ∧ WritesPaper.declaredValuesBound record ∧ WritesPaper.noWrittenNumbers record
  ∧ WritesPaper.judgedPass record
  ∧ WritesPaper.mainClaimStated record W ∧ WritesPaper.falseNodesNegated record ∧ WritesPaper.mainNotRewritten record

end MlReliabilityConditions
