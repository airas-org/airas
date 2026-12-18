import Mathlib
/-! ML研究の信頼性条件（docs/ml_reliability_conditions.md）を、Lean で定義したもの。研究によらない。

並びは、型、公理 A1〜A4 と A から作るもの（B）、R の中で使う補助の定義、共通の信頼性条件と commit の条件、小分類の順。
どの R も、A1〜A4 のどれか、または A から作った B（一致、未満、範囲）に、引数を渡したもの。R の説明の文は、表の「条件名（検証器、使う A か B）：検証するもの」。
小分類ごとに、まず R を、表の行と同じ順に並べ、その後に定義を置く。定義は、工程を表す文を、R の論理積としたもの。
どの定義も、先頭に commit の条件（CommitCondition）を持つ。どの定義にも入るので、共通にしている。
R は、Lean に渡された記録（record）と、文の変数の一部を受け取る。検証器が公理の行は A1〜A3、なしの行は中身の無い記号（opaque）で置く。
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

/-! ## 公理 A1〜A4 と、A から作るもの（B）

どの R も、A1〜A4 のどれか、または B に引数を渡したものである。R の前には、「どの…でも」（∀）、「どれかの…で」（∃）、
「どの i でも」（ForEachIndex）、「（…の場合）」（→）を置くことがある。
比べる値の型は変えない。構造体と並びは、フィールドごと、何番目ごとに一致で比べる。
「X は Y に含まれる」は「X は Y のどれかと一致する」（∃ と一致）、「X は Y に含まれない」は「X は Y のどれとも一致しない」と書く。
並びを問わない一致は、どの値でも、その値と一致するものの数が一致する、と書く。 -/

/-- 値を観測する仕組み（A1 の W）。 -/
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
  /-- AIRAS のパーサー（記録先の決められた場所から読む） -/
  | parser
  deriving DecidableEq, Inhabited

/-- A1（公理）：X の値は、W で観測される（読み取られる）。 -/
opaque Observed {α : Type} (way : ObservationWay) (value : α) : Prop

/-- A2（公理）：X の値は、K に記録される。 -/
opaque RecordedIn {σ α : Type} (store : σ) (value : α) : Prop

/-- A3（公理）：X の値は、機械的に Lean に渡される。 -/
opaque PassedToLean {α : Type} (value : α) : Prop

/-- A4：X は、Y 以下である。X と Y は同一の空間の要素で、その空間では反射律と反対称律が成り立つ。 -/
abbrev AtMost {α : Type} [LE α] [@Std.Refl α (· ≤ ·)] [@Std.Antisymm α (· ≤ ·)] (x y : α) : Prop := x ≤ y

/-- B（一致）：X は、Y と一致する。X ≤ Y であり、Y ≤ X である（A4 の両向き）。X = Y と同じ（matches_iff_eq）。 -/
abbrev Matches {α : Type} [LE α] [@Std.Refl α (· ≤ ·)] [@Std.Antisymm α (· ≤ ·)] (x y : α) : Prop :=
  AtMost x y ∧ AtMost y x

-- 大きな型（組の並びの Option など）だと、一致の両向きのまとまりで型クラスの探索が大きさの上限を超えるので、型によらずに置く
instance (priority := high) {α : Type} [LE α] [@Std.Refl α (· ≤ ·)] [@Std.Antisymm α (· ≤ ·)] [DecidableLE α] (x y : α) : Decidable (Matches x y) :=
  inferInstanceAs (Decidable (AtMost x y ∧ AtMost y x))

/-- x と y は、どちらも値が無いか、どちらも値があって一致する。 -/
abbrev OptionMatches {α : Type} [LE α] [@Std.Refl α (· ≤ ·)] [@Std.Antisymm α (· ≤ ·)] (x y : Option α) : Prop :=
  match x, y with
  | none, none => True
  | some a, some b => AtMost a b ∧ AtMost b a
  | _, _ => False

instance {α : Type} [LE α] [@Std.Refl α (· ≤ ·)] [@Std.Antisymm α (· ≤ ·)] [DecidableLE α] (x y : Option α) : Decidable (OptionMatches x y) :=
  match x, y with
  | none, none => isTrue trivial
  | some a, some b => inferInstanceAs (Decidable (AtMost a b ∧ AtMost b a))
  | none, some _ => isFalse id
  | some _, none => isFalse id

/-- 記録した値 x と y は、場所、チェックサム、数の値、項目の名前が、どれも一致する。 -/
abbrev ObservedValueMatches (x y : ObservedValue) : Prop :=
  AtMost x.location y.location ∧ AtMost y.location x.location ∧ OptionMatches x.checksum y.checksum ∧ OptionMatches x.number y.number
    ∧ AtMost x.fields y.fields ∧ AtMost y.fields x.fields

/-- データとプロンプトの組の並び xs と ys は、同じ数だけあり、どの番目の組も、データの値どうし、プロンプトどうしが一致する。 -/
abbrev PromptPairsMatch (xs ys : List (List ObservedValue × ObservedValue)) : Prop :=
  List.Forall₂ (fun x y => List.Forall₂ ObservedValueMatches x.1 y.1 ∧ ObservedValueMatches x.2 y.2) xs ys

/-- 項目 x と y は、名前、型、件数、1 件の形が、どれも一致する。 -/
abbrev FieldMatches (x y : Field) : Prop :=
  AtMost x.name y.name ∧ AtMost y.name x.name ∧ AtMost x.type y.type ∧ AtMost y.type x.type ∧ AtMost x.count y.count ∧ AtMost y.count x.count ∧ AtMost x.shape y.shape ∧ AtMost y.shape x.shape

/-- ファイル x と y は、場所とチェックサムが一致する。 -/
abbrev ObservedFileMatches (x y : ObservedFile) : Prop := AtMost x.location y.location ∧ AtMost y.location x.location ∧ AtMost x.checksum y.checksum ∧ AtMost y.checksum x.checksum

/-- データセットのファイル x と y は、場所、チェックサム、項目、パス、フォルダ、行が、どれも一致する。 -/
abbrev ObservedDatasetFileMatches (x y : ObservedDatasetFile) : Prop :=
  AtMost x.location y.location ∧ AtMost y.location x.location ∧ AtMost x.checksum y.checksum ∧ AtMost y.checksum x.checksum ∧ AtMost x.kind y.kind ∧ AtMost y.kind x.kind ∧ List.Forall₂ FieldMatches x.fields y.fields
    ∧ AtMost x.path y.path ∧ AtMost y.path x.path ∧ AtMost x.folder y.folder ∧ AtMost y.folder x.folder ∧ AtMost x.rows y.rows ∧ AtMost y.rows x.rows

/-- 呼び出し x と y は、関数、引数（設定値、数の設定値、渡された値）、戻り値、例外、読んだもの、書いたもの、乱数、プロセス、順番、引数が読めたかどうかが、どれも一致する。 -/
abbrev CallMatches (x y : Call) : Prop :=
  AtMost x.function y.function ∧ AtMost y.function x.function ∧ List.Forall₂ (fun a b => AtMost a b ∧ AtMost b a) x.settings y.settings
    ∧ List.Forall₂ (fun a b => AtMost a b ∧ AtMost b a) x.numericSettings y.numericSettings ∧ List.Forall₂ ObservedValueMatches x.arguments y.arguments
    ∧ List.Forall₂ ObservedValueMatches x.returned y.returned ∧ AtMost x.raised y.raised ∧ AtMost y.raised x.raised
    ∧ List.Forall₂ ObservedValueMatches x.reads y.reads ∧ List.Forall₂ ObservedValueMatches x.writes y.writes
    ∧ OptionMatches x.seed y.seed ∧ OptionMatches x.generator y.generator
    ∧ AtMost x.process y.process ∧ AtMost y.process x.process ∧ AtMost x.order y.order ∧ AtMost y.order x.order ∧ AtMost x.argumentsRead y.argumentsRead ∧ AtMost y.argumentsRead x.argumentsRead

-- 一致が 13 個の論理積で、型クラスの探索が大きさの上限を超えるので、置く
instance (x y : Call) : Decidable (CallMatches x y) := by unfold CallMatches; exact inferInstance

/-- 層 x と y は、種類と大きさが一致する。 -/
abbrev LayerMatches (x y : Layer) : Prop := AtMost x.kind y.kind ∧ AtMost y.kind x.kind ∧ AtMost x.size y.size ∧ AtMost y.size x.size

/-- 環境 x と y は、OS の名前と版、カーネルのリリース、CPU の型と命令セット、物理コア数、論理 CPU 数、メモリ、GPU の名前、ノード数が、どれも一致する。 -/
abbrev EnvironmentMatches (x y : Environment) : Prop :=
  AtMost x.osName y.osName ∧ AtMost y.osName x.osName ∧ AtMost x.osVersion y.osVersion ∧ AtMost y.osVersion x.osVersion ∧ AtMost x.kernelRelease y.kernelRelease ∧ AtMost y.kernelRelease x.kernelRelease
    ∧ AtMost x.cpuModel y.cpuModel ∧ AtMost y.cpuModel x.cpuModel ∧ AtMost x.cpuArchitecture y.cpuArchitecture ∧ AtMost y.cpuArchitecture x.cpuArchitecture
    ∧ AtMost x.physicalCoreCount y.physicalCoreCount ∧ AtMost y.physicalCoreCount x.physicalCoreCount ∧ AtMost x.logicalCpuCount y.logicalCpuCount ∧ AtMost y.logicalCpuCount x.logicalCpuCount
    ∧ AtMost x.memoryGibibytes y.memoryGibibytes ∧ AtMost y.memoryGibibytes x.memoryGibibytes ∧ AtMost x.gpuNames y.gpuNames ∧ AtMost y.gpuNames x.gpuNames ∧ AtMost x.nodeCount y.nodeCount ∧ AtMost y.nodeCount x.nodeCount

/-- 並列数 x と y は、スレッド数、プロセス数、GPU 数が、どれも一致する。 -/
abbrev ParallelismMatches (x y : Parallelism) : Prop :=
  AtMost x.threadCount y.threadCount ∧ AtMost y.threadCount x.threadCount ∧ AtMost x.processCount y.processCount ∧ AtMost y.processCount x.processCount ∧ AtMost x.gpuCount y.gpuCount ∧ AtMost y.gpuCount x.gpuCount

/-- B（未満）：X は、Y 未満である。X ≤ Y であり、Y ≤ X ではない。X ≤ Y であり、B1(X, Y) ではない、と同じ（lessThan_iff_atMost_and_not_matches）。 -/
abbrev LessThan {α : Type} [LE α] [@Std.Refl α (· ≤ ·)] [@Std.Antisymm α (· ≤ ·)] (x y : α) : Prop := AtMost x y ∧ ¬ AtMost y x

/-- B（範囲）：T は、L 以上 H 以下である。 -/
abbrev InRange {α : Type} [LE α] [@Std.Refl α (· ≤ ·)] [@Std.Antisymm α (· ≤ ·)] (l t h : α) : Prop := AtMost l t ∧ AtMost t h

/-- 一致は、反射律と反対称律から、等しいことと同じになる。 -/
theorem matches_iff_eq {α : Type} [LE α] [@Std.Refl α (· ≤ ·)] [@Std.Antisymm α (· ≤ ·)] (x y : α) : Matches x y ↔ x = y :=
  ⟨fun h => Std.Antisymm.antisymm x y h.1 h.2,
   fun h => h ▸ ⟨Std.Refl.refl (r := fun a b : α => a ≤ b) x, Std.Refl.refl (r := fun a b : α => a ≤ b) x⟩⟩

/-- 未満は、以下であって一致しないことと同じである。 -/
theorem lessThan_iff_atMost_and_not_matches {α : Type} [LE α] [@Std.Refl α (· ≤ ·)] [@Std.Antisymm α (· ≤ ·)] (x y : α) :
    LessThan x y ↔ AtMost x y ∧ ¬ Matches x y :=
  ⟨fun h => ⟨h.1, fun m => h.2 m.2⟩, fun h => ⟨h.1, fun yx => h.2 ⟨h.1, yx⟩⟩⟩

/-! ## R の中で使う補助の定義 -/

/-- 値を引く鍵。ファイルは場所、メモリの値は中身の SHA-256。 -/
def ObservedValue.key (v : ObservedValue) : String :=
  if (fun a b => AtMost a b ∧ AtMost b a) v.location "memory" then v.checksum.getD "" else v.location

/-- 長さ 0 のバイト列の SHA-256。中身が空の値は、checksum がこれである。 -/
def emptyChecksum : String := "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"

/-- 中身が空の値か。 -/
def ObservedValue.isEmpty (d : ObservedValue) : Bool := decide (OptionMatches d.checksum (some emptyChecksum))

/-- 関数 f の呼び出し（呼んだ順）。 -/
abbrev Record.callsOf (record : Record) (f : String) : List Call := record.calls.filter fun c => decide (AtMost c.function f ∧ AtMost f c.function)

/-- 関数 f の呼び出しのうち、p に合うもの（「データ X を受け取った関数 f の呼び出し」など）。 -/
abbrev Record.callsWhere (record : Record) (f : String) (p : Call → Prop) [DecidablePred p] : List Call :=
  (record.callsOf f).filter (fun c => decide (p c))

/-- 系列（1 問の呼び出しの並び）。自分の呼び出しがある子孫のプロセスごとに、そのプロセスの呼び出しと、
親のプロセスで、そのプロセスが動いている間に始まった呼び出しを、順に並べたもの。そうしたプロセスが無ければ、記録の呼び出し全体を 1 つの系列とする。 -/
def Record.series (record : Record) : List (List Call) :=
  match record.processes.filter (fun p => p.parent.isSome && record.calls.any fun c => decide (AtMost c.process p.process ∧ AtMost p.process c.process)) with
  | [] => [record.calls]
  | children => children.map fun p =>
      record.calls.filter fun c => decide (AtMost c.process p.process ∧ AtMost p.process c.process
        ∨ (OptionMatches (some c.process) p.parent ∧ AtMost p.started c.order ∧ AtMost c.order p.ended ∧ ¬ AtMost p.ended c.order))

/-- 関数 f の呼び出しごとに、同じ系列で、それより前に始まった関数 g の呼び出しが返した値を並べたもの（呼び出しの順）。 -/
def Record.earlierReturnsInSeries (record : Record) (f g : String) : List (List ObservedValue) :=
  -- 系列は呼び出しごとに作り直さず、1 回だけ作る（let を展開すると元の式）
  let series := record.series
  (record.callsOf f).map fun c =>
    -- c を含む最初の系列（無ければ空）
    let first : List Call := match series.filter (fun s => decide (∃ c' ∈ s, CallMatches c c')) with
      | s :: _ => s
      | [] => []
    (first.filter fun c' => decide (AtMost c'.function g ∧ AtMost g c'.function ∧ AtMost c'.order c.order ∧ ¬ AtMost c.order c'.order)).flatMap (·.returned)

/-- 関数 f が送ったリクエスト（中継の記録）。 -/
abbrev Record.exchangesOf (record : Record) (f : String) : List Exchange := record.exchanges.filter fun e => decide (AtMost e.function f ∧ AtMost f e.function)

/-- フォルダ folder を、operation（"read" か "write"）した関数と、ファイルの数。 -/
abbrev Record.operationsOn (record : Record) (operation folder : String) : List (String × ℕ) :=
  (record.folderOperations.filter fun o => decide (AtMost o.operation operation ∧ AtMost operation o.operation ∧ AtMost o.folder folder ∧ AtMost folder o.folder)).map (fun o => (o.function, o.fileCount))

/-- 組の並び ps のうち、1 つ目が k の組の、2 つ目を並べたもの（無ければ空）。 -/
abbrev valuesAt {β : Type} (ps : List (String × β)) (k : String) : List β := (ps.filter fun p => decide (AtMost p.1 k ∧ AtMost k p.1)).map (·.2)

/-- 値の集まり ds の、行の SHA-256。 -/
abbrev Record.rowsOf (record : Record) (ds : List ObservedValue) : List String :=
  -- 鍵ごとに、最初の行の並び（無ければ空）
  ds.flatMap fun d => match valuesAt record.rows d.key with
    | r :: _ => r
    | [] => []

/-- 値の鍵 keys の、行の SHA-256。 -/
abbrev Record.rowsOfKeys (record : Record) (keys : List String) : List String :=
  keys.flatMap fun k => match valuesAt record.rows k with
    | r :: _ => r
    | [] => []

/-- 行の並び a と b は、どの行でも、その行と一致するものの数が同じである。 -/
def SameRows (a b : List String) : Prop :=
  ∀ u ∈ a ++ b, AtMost (a.countP fun v => decide (AtMost u v ∧ AtMost v u)) (b.countP fun v => decide (AtMost u v ∧ AtMost v u)) ∧ AtMost (b.countP fun v => decide (AtMost u v ∧ AtMost v u)) (a.countP fun v => decide (AtMost u v ∧ AtMost v u))

/-- a と b を並べ替えたものが同じことと、SameRows a b は同値である。 -/
theorem sameRows_iff_sorted (a b : List String) :
    a.mergeSort (fun x y => decide (x ≤ y)) = b.mergeSort (fun x y => decide (x ≤ y)) ↔ SameRows a b := by
  have count_eq : ∀ (u : String) (l : List String), (l.countP fun v => decide (AtMost u v ∧ AtMost v u)) = l.count u := by
    intro u l
    unfold List.count
    apply List.countP_congr
    intro x _
    have : AtMost u x ∧ AtMost x u ↔ x = u := by rw [eq_comm]; exact le_antisymm_iff.symm
    simp [this]
  have perm_iff : a.Perm b ↔ SameRows a b := by
    rw [List.perm_iff_count]
    constructor
    · intro h u _
      simp only [Matches, AtMost, count_eq, h u, le_refl, and_self]
    · intro h u
      by_cases hu : u ∈ a ++ b
      · have := h u hu
        simp only [Matches, AtMost, count_eq] at this
        exact le_antisymm this.1 this.2
      · rw [List.mem_append, not_or] at hu
        rw [List.count_eq_zero_of_not_mem hu.1, List.count_eq_zero_of_not_mem hu.2]
  rw [← perm_iff]
  have sorted : ∀ l : List String, (l.mergeSort fun x y => decide (x ≤ y)).Pairwise (· ≤ ·) := by
    intro l
    have := List.pairwise_mergeSort (le := fun x y : String => decide (x ≤ y))
      (fun a b c hab hbc => by simp only [decide_eq_true_eq] at *; exact le_trans hab hbc)
      (fun a b => by simpa using le_total a b) l
    simpa using this
  constructor
  · intro h
    exact (List.mergeSort_perm a _).symm.trans (h ▸ List.mergeSort_perm b _)
  · intro h
    exact List.Perm.eq_of_pairwise (fun x y _ _ hxy hyx => le_antisymm hxy hyx) (sorted a) (sorted b)
      ((List.mergeSort_perm a _).trans (h.trans (List.mergeSort_perm b _).symm))

-- 計算は、並べ替えて比べる（数え上げだと、行の数の 2 乗の計算になるため）
instance (a b : List String) : Decidable (SameRows a b) := decidable_of_iff _ (sameRows_iff_sorted a b)

/-- 仕様 s の検査の結果（検証器は、仕様の名前ごとに 1 つ作る。無ければ空）。 -/
abbrev Record.codeChecksOf (record : Record) (s : String) : List CodeCheck :=
  record.codeChecks.filter fun k => decide (AtMost k.specification s ∧ AtMost s k.specification)

/-- 文献 source の場所 location の記載（無ければ空）。 -/
abbrev Record.literatureEntriesOf (record : Record) (source location : String) : List LiteratureEntry :=
  record.literatureEntries.filter fun e => decide (AtMost e.source source ∧ AtMost source e.source ∧ AtMost e.location location ∧ AtMost location e.location)

/-- 場所 location の、観点 aspect の LLM as a judge の判定（無ければ空）。 -/
abbrev Record.literatureJudgementsOf (record : Record) (location aspect : String) : List LiteratureJudgement :=
  record.literatureJudgements.filter fun j => decide (AtMost j.location location ∧ AtMost location j.location ∧ AtMost j.aspect aspect ∧ AtMost aspect j.aspect)

/-- 場所 location の、観点 aspect の比較（無ければ空）。 -/
abbrev Record.literatureComparisonsOf (record : Record) (location aspect : String) : List LiteratureComparison :=
  record.literatureComparisons.filter fun k => decide (AtMost k.location location ∧ AtMost location k.location ∧ AtMost k.aspect aspect ∧ AtMost aspect k.aspect)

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
  AtMost xs.length ys.length ∧ AtMost ys.length xs.length ∧ ∀ p ∈ xs.zip ys, P p.1 p.2

/-- どの i でも、xs、ys、zs の i 番目は P に合う（3 つは同じ数だけある）。 -/
abbrev ForEachIndex₃ {α β γ : Type} (xs : List α) (ys : List β) (zs : List γ) (P : α → β → γ → Prop) : Prop :=
  AtMost xs.length ys.length ∧ AtMost ys.length xs.length ∧ AtMost ys.length zs.length ∧ AtMost zs.length ys.length ∧ ∀ p ∈ (xs.zip ys).zip zs, P p.1.1 p.1.2 p.2

/-! ## 公理に置く記号 -/

/-- 図の場所 location から読んだ値は、記載 content と一致する。 -/
opaque FigureValueRead (location content : String) : Prop

/-! ## 共通の信頼性条件の定義

どの小分類でも同じ文で入る行（artifact の digest、仕様 S、引数、乱数、系列、agent のログ）と、commit の条件。 -/

/-- artifact からの読み取り条件（GitHub、A4）：取得した artifact の digest は、GitHub が記録した digest と一致する。 -/
abbrev DigestMatches (record : Record) : Prop := AtMost record.downloadedArtifactDigest record.artifact.digest ∧ AtMost record.artifact.digest record.downloadedArtifactDigest

namespace Specification
/-- コードの条件（Lean、A4）：Lean に渡された、この工程の仕様 S の検査の結果（ビルドの成否、ライブラリの外で定義した宣言の集まり、ライブラリに無い名前の集まり）は、構成、インターフェース、振る舞いをすべて定義している場合の値（成功、空、空）と一致する。 -/
abbrev complete (record : Record) (s : String) : Prop :=
  List.Forall₂ (fun a b => AtMost a b ∧ AtMost b a) ((record.codeChecksOf s).map fun k =>
      (k.specificationCheck.built, k.specificationCheck.declarationsOutsideLibrary, k.specificationCheck.namesMissingFromLibrary)) [(true, [], [])]
/-- コードの条件（形式化の忠実性検証（機械的検証）、一致）：Lean に渡された、形式化の忠実性検証の「仕様 S の振る舞いで指定した場所（ファイル、関数）に、この工程の実験コードがある」の判定は、true と一致する。 -/
abbrev codeAtLocation (record : Record) (s : String) : Prop :=
  AtMost ((record.codeChecksOf s).map (·.codeLocationFound)) [true] ∧ AtMost [true] ((record.codeChecksOf s).map (·.codeLocationFound))
/-- コードの条件（形式化の忠実性検証（機械的検証）、一致）：Lean に渡された、形式化の忠実性検証の「この工程の実験コードの入力と出力の型注釈は、型の対応表で、仕様 S の型と対応する」の判定は、pass と一致する。 -/
abbrev typesCorrespond (record : Record) (s : String) : Prop :=
  AtMost ((record.codeChecksOf s).map (·.typeCheck.verdict)) ["pass"] ∧ AtMost ["pass"] ((record.codeChecksOf s).map (·.typeCheck.verdict))
/-- コードの条件（形式化の忠実性検証（機械的検証）、一致）：Lean に渡された、形式化の忠実性検証の「この工程の実験コードの入力と出力の値の範囲は、仕様 S の範囲と一致する」の判定は、pass と一致する。 -/
abbrev rangesMatch (record : Record) (s : String) : Prop :=
  AtMost ((record.codeChecksOf s).map (·.rangeCheck.verdict)) ["pass"] ∧ AtMost ["pass"] ((record.codeChecksOf s).map (·.rangeCheck.verdict))
/-- コードの条件（形式化の忠実性検証（機械的検証）、一致）：Lean に渡された、仕様 S の構成で指定したもの（ライブラリ、部品、層の並び、設定値）のうち、この工程の実験コードに無いものの集まりは、空の集まりと一致する。 -/
abbrev configurationInCode (record : Record) (s : String) : Prop :=
  AtMost ((record.codeChecksOf s).map (·.configurationCheck.missingFromCode)) [[]] ∧ AtMost [[]] ((record.codeChecksOf s).map (·.configurationCheck.missingFromCode))
/-- コードの条件（形式化の忠実性検証（機械的検証）、一致）：Lean に渡された、この工程の実験コードが呼ぶものと読む環境変数のうち、仕様 S の構成に無いものの集まりは、空の集まりと一致する（値を変えない組み込みの関数など、共通の一覧にあるものを除く）。 -/
abbrev callsInConfiguration (record : Record) (s : String) : Prop :=
  AtMost ((record.codeChecksOf s).map (·.configurationCheck.outsideConfiguration)) [[]] ∧ AtMost [[]] ((record.codeChecksOf s).map (·.configurationCheck.outsideConfiguration))
/-- コードの条件（形式化の忠実性検証（機械的検証）、一致）：Lean に渡された、この工程の実験コードの失敗のうち、例外として投げず、例外の値（種類とメッセージ）を出力に入れて返してもいないものの集まりは、空の集まりと一致する。 -/
abbrev failuresReported (record : Record) (s : String) : Prop :=
  AtMost ((record.codeChecksOf s).map (·.behaviorCheck.hiddenFailures)) [[]] ∧ AtMost [[]] ((record.codeChecksOf s).map (·.behaviorCheck.hiddenFailures))
/-- コードの条件（形式化の忠実性検証（機械的検証）、一致）：Lean に渡された、この工程の実験コードの副作用のうち、宣言した経路に無いもの（グローバル変数と環境変数の書き換えを含む）の集まりは、空の集まりと一致する。 -/
abbrev sideEffectsDeclared (record : Record) (s : String) : Prop :=
  AtMost ((record.codeChecksOf s).map (·.behaviorCheck.undeclaredSideEffects)) [[]] ∧ AtMost [[]] ((record.codeChecksOf s).map (·.behaviorCheck.undeclaredSideEffects))
/-- コードの条件（形式化の忠実性検証（LLM as a judge）、一致）：Lean に渡された、LLM as a judge の「この工程の実験コードのうち、機械検証（型、値の範囲、構成、振る舞い）が見ていない部分に、仕様 S に書かれていないデータ固有の分岐、データリーク、評価結果による選択は無く、ほかにも仕様 S に反する所は無い」の判定は、pass と一致する。 -/
abbrev judgedPass (record : Record) (s : String) : Prop :=
  AtMost ((record.codeChecksOf s).map (·.judgement.verdict)) ["pass"] ∧ AtMost ["pass"] ((record.codeChecksOf s).map (·.judgement.verdict))
end Specification

/-- コードの条件（Lean、A4）：関数 F のどの呼び出しでも、宣言した引数（設定値）のどれも、Lean に渡された引数（設定値）のどれかと一致する。 -/
abbrev SettingsMatch (record : Record) (F : DeclaredFunction) : Prop :=
  ∀ c ∈ record.callsOf F.name, ∀ u ∈ F.settings, ∃ v ∈ c.settings, AtMost u v ∧ AtMost v u

/-- 乱数の条件（Lean、A4）：関数 F のどの呼び出しでも、Lean に渡されたシードは、宣言したシードと一致する。 -/
abbrev SeedMatches (record : Record) (f : String) (seed : Option ℕ) : Prop := ∀ c ∈ record.callsOf f, OptionMatches c.seed seed

/-- 乱数の条件（Lean、A4）：関数 F のどの呼び出しでも、Lean に渡された乱数生成器（ライブラリの生成器の名前）は、宣言した乱数生成器と一致する。 -/
abbrev GeneratorMatches (record : Record) (f : String) (generator : Option String) : Prop :=
  ∀ c ∈ record.callsOf f, OptionMatches c.generator generator

/-- artifact への記録条件（Lean、A4）：関数 F のどの呼び出しでも、Lean に渡された、引数が読めたかどうかは、true と一致する。 -/
abbrev ArgumentsRead (record : Record) (f : String) : Prop := ∀ c ∈ record.callsOf f, AtMost c.argumentsRead true ∧ AtMost true c.argumentsRead

/-- 入力と出力の条件（Lean、A4）：どの系列でも、関数 F のどの呼び出しでも、渡された X のどの値も、同じ系列でそれより前に始まった呼び出しが返したか書いたもののどれかと一致する。 -/
abbrev FromEarlierInSeries (record : Record) (f : String) (X : List ObservedValue) : Prop :=
  ∀ s ∈ record.series, ∀ c ∈ s, AtMost c.function f ∧ AtMost f c.function → ∀ x ∈ c.inputs, (∃ y ∈ X, ObservedValueMatches x y) →
    ∃ r ∈ ((s.filter fun c' => decide (AtMost c'.order c.order ∧ ¬ AtMost c.order c'.order)).flatMap fun c' => c'.returned ++ c'.writes), ObservedValueMatches x r

/-- コードの条件（Lean、A4）：（上限を宣言した場合）どの系列でも、Lean に渡された関数 F の呼び出しの数は、宣言した上限以下である。 -/
abbrev CallsWithinSeriesLimit (record : Record) (f : String) (n : Option ℕ) : Prop :=
  ∀ m ∈ n.toList, ∀ s ∈ record.series, AtMost (s.filter fun c => decide (AtMost c.function f ∧ AtMost f c.function)).length m

/-- コードの条件（Lean、A4）：関数 F のどの呼び出しも、系列を合わせた呼び出しのどれかと一致する。 -/
abbrev CallsInSeries (record : Record) (f : String) : Prop :=
  ∀ c ∈ record.callsOf f, ∃ r ∈ record.series.flatten, CallMatches c r

/-- ログの改変の条件（Agentのログを検証する（ログの改変の検知）、一致）：Lean に渡された、ログの改変の検知の数（hook がハッシュチェーンの値を足していない道具の呼び出しの数、ログから計算し直したハッシュチェーンと合わない値の数、GitHub にあるログの書き換えと削除の数）は、どれも 0 と一致する。 -/
abbrev AgentLogIntact (record : Record) : Prop :=
  AtMost record.agentLog.unanchoredToolCallCount 0 ∧ AtMost 0 record.agentLog.unanchoredToolCallCount ∧ AtMost record.agentLog.mismatchedAnchorCount 0 ∧ AtMost 0 record.agentLog.mismatchedAnchorCount ∧
    AtMost record.agentLog.rewriteCount 0 ∧ AtMost 0 record.agentLog.rewriteCount

/-- リーク防止の条件（Agentのログを検証する（ログの改変の検知）、A4）：Lean に渡された、実験の run の起動より後に hook が GitHub にログを足した回数は、1 以上である。 -/
abbrev AgentLogContinues (record : Record) : Prop := AtMost 1 record.agentLog.pushCountAfterRunStart

/-- リーク防止の条件（Agentのログを検証する（ブラックリストとの照合）、一致）：宣言したブラックリスト B（場所、中身の行ごとのハッシュ値）のどれも、Lean に渡された、agent のログと照合したブラックリストのどれかと一致する。 -/
abbrev BlacklistChecked (record : Record) (B : Blacklist) : Prop :=
  (∀ u ∈ B.locations, ∃ v ∈ record.agentLog.checkedLocations, AtMost u v ∧ AtMost v u)
    ∧ ∀ u ∈ B.rowHashes, ∃ v ∈ record.agentLog.checkedRowHashes, AtMost u v ∧ AtMost v u

/-- リーク防止の条件（Agentのログを検証する（ブラックリストとの照合）、一致）：Lean に渡された、ブラックリストとの照合で一致があった場所（道具の呼び出しの引数に現れた場所、道具の戻り値に中身の行が現れた場所）のどれも、宣言したブラックリスト B の場所のどれとも一致しない。 -/
abbrev BlacklistNotHit (record : Record) (B : Blacklist) : Prop :=
  ∀ u ∈ record.agentLog.locationHits ++ record.agentLog.contentHits, ∀ v ∈ B.locations, ¬ (AtMost u v ∧ AtMost v u)

namespace FolderUse
/-- コードの条件（Lean、A4）：Lean に渡された、フォルダ u の operation の関数の並びは、宣言した関数の並びと一致する。 -/
abbrev functionsMatch (record : Record) (operation : String) (u : FolderUse) : Prop :=
  AtMost ((record.operationsOn operation u.folder).map (·.1)) (u.functions.map (·.1)) ∧ AtMost (u.functions.map (·.1)) ((record.operationsOn operation u.folder).map (·.1))
/-- コードの条件（Lean、A4）：（数を宣言した場合）どの関数でも、Lean に渡された、フォルダ u の operation のファイルの数は、宣言した数と一致する。 -/
abbrev countsMatch (record : Record) (operation : String) (u : FolderUse) : Prop :=
  ∀ p ∈ (record.operationsOn operation u.folder).zip u.functions, ∀ n ∈ p.2.2.exactly?.toList, AtMost p.1.2 n ∧ AtMost n p.1.2
/-- コードの条件（Lean、A4）：（上限を宣言した場合）どの関数でも、Lean に渡された、フォルダ u の operation のファイルの数は、宣言した上限以下である。 -/
abbrev countsWithinLimit (record : Record) (operation : String) (u : FolderUse) : Prop :=
  ∀ p ∈ (record.operationsOn operation u.folder).zip u.functions, ∀ n ∈ p.2.2.atMost?.toList, AtMost p.1.2 n
end FolderUse

/-! ## commit の条件 -/

namespace CommitCondition
/-- artifact への記録条件（公理、A1）：workflow ファイルが checkout した commit の値は、プロセスの外で観測される。 -/
abbrev checkoutObserved (record : Record) : Prop := Observed .outsideProcess record.verifiedCommit
/-- artifact への記録条件（公理、A2）：workflow ファイルが checkout した commit の値は、artifact に記録される。 -/
abbrev checkoutRecorded (record : Record) : Prop := RecordedIn record.artifact record.verifiedCommit
/-- artifact からの読み取り条件（公理、A1）：commit の値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop := Observed .parser record.verifiedCommit
/-- artifact からの読み取り条件（公理、A3）：commit の値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop := PassedToLean record.verifiedCommit
/-- 宣言一致の条件（Lean、A4）：Lean に渡された commit は、宣言した commit と一致する。 -/
abbrev commitMatches (record : Record) : Prop := AtMost record.verifiedCommit record.declaredCommit ∧ AtMost record.declaredCommit record.verifiedCommit
/-- HARKing の条件（GitHub、A4）：検証の時の宣言のチェックサムは、実験の run の時の宣言のチェックサムと一致する（宣言は、実験の run が始まる前の commit に含まれている）。 -/
abbrev declarationBeforeRun (record : Record) : Prop :=
  AtMost record.declarationChecksumAtVerification record.declarationChecksumAtExperimentRun ∧ AtMost record.declarationChecksumAtExperimentRun record.declarationChecksumAtVerification
end CommitCondition

/-- commit の条件（HARKing の条件を含む）。どの定義にも入るので、共通にしている。対象の commit は、宣言した commit（record.declaredCommit）。 -/
abbrev CommitCondition (record : Record) : Prop :=
  CommitCondition.checkoutObserved record ∧ CommitCondition.checkoutRecorded record ∧ DigestMatches record ∧ CommitCondition.readByParser record ∧ CommitCondition.passedToLean record
  ∧ CommitCondition.commitMatches record ∧ CommitCondition.declarationBeforeRun record

/-! ## ハードウェア・OS -/

/-! ### 信頼性条件の定義 -/
namespace UsesEnvironment
/-- artifact への記録条件（公理、A1）：実験に使われた計算機（OS の名前と版、カーネルの版、CPU と GPU のデバイス名、コア数、スレッド数、メモリの容量、台数）の値は、プロセスの外で観測される。 -/
abbrev machineObserved (record : Record) : Prop := Observed .outsideProcess record.environment
/-- artifact への記録条件（公理、A2）：実験に使われた計算機（OS の名前と版、カーネルの版、CPU と GPU のデバイス名、コア数、スレッド数、メモリの容量、台数）の値は、artifact に記録される。 -/
abbrev machineRecorded (record : Record) : Prop := RecordedIn record.artifact record.environment
/-- artifact への記録条件（公理、A1）：並列数（スレッド数、プロセス数、使う GPU の数）の値は、実験のプロセスの起動時の受け渡しで観測される。 -/
abbrev parallelismObserved (record : Record) : Prop := Observed .processStart record.parallelism
/-- artifact への記録条件（公理、A2）：並列数（スレッド数、プロセス数、使う GPU の数）の値は、artifact に記録される。 -/
abbrev parallelismRecorded (record : Record) : Prop := RecordedIn record.artifact record.parallelism
/-- artifact への記録条件（公理、A1）：実験のプロセス（スレッド数、プロセス数、GPU を使うプロセスの数、メモリ使用量）の値は、実行中の読み取りで観測される。 -/
abbrev usageObserved (record : Record) : Prop := Observed .whileRunning record.sampledUsage
/-- artifact への記録条件（公理、A2）：実験のプロセス（スレッド数、プロセス数、GPU を使うプロセスの数、メモリ使用量）の値は、artifact に記録される。 -/
abbrev usageRecorded (record : Record) : Prop := RecordedIn record.artifact record.sampledUsage
/-- artifact への記録条件（公理、A1）：実験のプロセスの最大メモリ使用量の値は、終了時の受け取りで観測される。 -/
abbrev maxMemoryObserved (record : Record) : Prop := Observed .processEnd record.maxMemoryMebibytes
/-- artifact への記録条件（公理、A2）：実験のプロセスの最大メモリ使用量の値は、artifact に記録される。 -/
abbrev maxMemoryRecorded (record : Record) : Prop := RecordedIn record.artifact record.maxMemoryMebibytes
/-- artifact への記録条件（公理、A1）：別の計算機で動かした実行（送ったコードとファイル、作業の場所の最初のファイル、記録のチェックサム）の値は、プロセスの外で観測される。 -/
abbrev remoteRunObserved (record : Record) : Prop := Observed .outsideProcess record.remoteRun
/-- artifact への記録条件（公理、A2）：別の計算機で動かした実行（送ったコードとファイル、作業の場所の最初のファイル、記録のチェックサム）の値は、artifact に記録される。 -/
abbrev remoteRunRecorded (record : Record) : Prop := RecordedIn record.artifact record.remoteRun
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop :=
  Observed .parser (record.environment, record.parallelism, record.sampledUsage, record.maxMemoryMebibytes, record.remoteRun)
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop :=
  PassedToLean (record.environment, record.parallelism, record.sampledUsage, record.maxMemoryMebibytes, record.remoteRun)
/-- 宣言一致の条件（Lean、A4）：Lean に渡された計算機の値は、宣言した計算機の値と一致する。 -/
abbrev environmentMatches (record : Record) (E : DeclaredHardwareAndOs) : Prop := EnvironmentMatches record.environment E.environment
/-- 宣言一致の条件（Lean、A4）：Lean に渡された並列数は、宣言した並列数と一致する。 -/
abbrev parallelismMatches (record : Record) (E : DeclaredHardwareAndOs) : Prop := ParallelismMatches record.parallelism E.parallelism
/-- 宣言一致の条件（Lean、A4）：Lean に渡された実行中の値（スレッド数、プロセス数、GPU を使うプロセスの数）は、それぞれ Lean に渡された並列数（スレッド数 × プロセス数、プロセス数、GPU の数）以下である。 -/
abbrev usageWithinParallelism (record : Record) : Prop :=
  AtMost record.sampledUsage.peakThreadCount (record.parallelism.threadCount * record.parallelism.processCount) ∧
    AtMost record.sampledUsage.peakProcessCount record.parallelism.processCount ∧
    AtMost record.sampledUsage.peakGpuProcessCount record.parallelism.gpuCount
/-- 宣言一致の条件（Lean、A4）：Lean に渡された実行中のメモリ使用量は、Lean に渡された最大メモリ使用量以下である。 -/
abbrev usageWithinMaxMemory (record : Record) : Prop := AtMost record.sampledUsage.peakMemoryMebibytes record.maxMemoryMebibytes
/-- 宣言一致の条件（Lean、A4）：Lean に渡された最大メモリ使用量は、宣言した上限以下である。 -/
abbrev maxMemoryWithinLimit (record : Record) (E : DeclaredHardwareAndOs) : Prop := AtMost record.maxMemoryMebibytes E.memoryUsageLimitMebibytes
/-- 宣言一致の条件（Lean、A4）：宣言した、別の計算機で動かすかどうかは、Lean に渡された、別の計算機で動かした実行があるかどうかと一致する。 -/
abbrev remoteMatches (record : Record) (E : DeclaredHardwareAndOs) : Prop := AtMost E.remote record.remoteRun.isSome ∧ AtMost record.remoteRun.isSome E.remote
/-- 宣言一致の条件（Lean、A4）：（別の計算機で動かす場合）計算機に送ったコードのチェックサムは、宣言した commit のコードのチェックサムと一致する。 -/
abbrev sentCodeMatches (record : Record) (E : DeclaredHardwareAndOs) : Prop :=
  AtMost E.remote true ∧ AtMost true E.remote → OptionMatches (record.remoteRun.map (·.sentCodeChecksum)) (record.remoteRun.map (·.declaredCodeChecksum))
/-- 宣言一致の条件（Lean、A4）：（別の計算機で動かす場合）どの値でも、計算機の作業の場所の最初のファイルのうちその値と一致するものの数は、送ったコードのファイルのうちその値と一致するものの数と一致する。 -/
abbrev freshWorkspace (record : Record) (E : DeclaredHardwareAndOs) : Prop :=
  AtMost E.remote true ∧ AtMost true E.remote → ∀ r ∈ record.remoteRun.toList,
    ∀ u ∈ r.initialWorkspaceFiles ++ r.sentCodeFiles,
      AtMost ((r.initialWorkspaceFiles).countP fun v => decide (AtMost u v ∧ AtMost v u)) ((r.sentCodeFiles).countP fun v => decide (AtMost u v ∧ AtMost v u)) ∧ AtMost ((r.sentCodeFiles).countP fun v => decide (AtMost u v ∧ AtMost v u)) ((r.initialWorkspaceFiles).countP fun v => decide (AtMost u v ∧ AtMost v u))
/-- 宣言一致の条件（Lean、A4）：（別の計算機で動かす場合）持ち帰った記録のチェックサムは、計算機の側で計算したチェックサムと一致する。 -/
abbrev returnedRecordMatches (record : Record) (E : DeclaredHardwareAndOs) : Prop :=
  AtMost E.remote true ∧ AtMost true E.remote → OptionMatches (record.remoteRun.map (·.returnedChecksum)) (record.remoteRun.map (·.remoteChecksum))
end UsesEnvironment

/-! ### 定義 -/
/-- 計算環境 E を使用する。 -/
abbrev UsesEnvironment (record : Record) (E : DeclaredHardwareAndOs) : Prop :=
  CommitCondition record
  ∧ UsesEnvironment.machineObserved record ∧ UsesEnvironment.machineRecorded record ∧ UsesEnvironment.parallelismObserved record ∧ UsesEnvironment.parallelismRecorded record
  ∧ UsesEnvironment.usageObserved record ∧ UsesEnvironment.usageRecorded record ∧ UsesEnvironment.maxMemoryObserved record ∧ UsesEnvironment.maxMemoryRecorded record ∧ UsesEnvironment.remoteRunObserved record ∧ UsesEnvironment.remoteRunRecorded record
  ∧ DigestMatches record ∧ UsesEnvironment.readByParser record ∧ UsesEnvironment.passedToLean record
  ∧ UsesEnvironment.environmentMatches record E ∧ UsesEnvironment.parallelismMatches record E
  ∧ UsesEnvironment.usageWithinParallelism record ∧ UsesEnvironment.usageWithinMaxMemory record
  ∧ UsesEnvironment.maxMemoryWithinLimit record E ∧ UsesEnvironment.remoteMatches record E
  ∧ UsesEnvironment.sentCodeMatches record E ∧ UsesEnvironment.freshWorkspace record E
  ∧ UsesEnvironment.returnedRecordMatches record E

/-! ## コード・依存ライブラリ -/

/-! ### 信頼性条件の定義 -/
namespace UsesCode
/-- artifact への記録条件（公理、A1）：実験に使われた言語と依存ライブラリ（言語、ランタイムの版、依存ライブラリの名前と版、git から入れたライブラリの取得元と commit）の値は、プロセスの外で観測される。 -/
abbrev languageObserved (record : Record) : Prop :=
  Observed .outsideProcess (record.code.language, record.code.dependencies, record.code.gitDependencies)
/-- artifact への記録条件（公理、A2）：実験に使われた言語と依存ライブラリ（言語、ランタイムの版、依存ライブラリの名前と版、git から入れたライブラリの取得元と commit）の値は、artifact に記録される。 -/
abbrev languageRecorded (record : Record) : Prop :=
  RecordedIn record.artifact (record.code.language, record.code.dependencies, record.code.gitDependencies)
/-- artifact への記録条件（公理、A1）：実行（実行コマンド、引数、設定）の値は、実験のプロセスの起動時の受け渡しで観測される。 -/
abbrev executionObserved (record : Record) : Prop :=
  Observed .processStart (record.code.setupCommand, record.code.command, record.code.environmentVariables)
/-- artifact への記録条件（公理、A2）：実行（実行コマンド、引数、設定）の値は、artifact に記録される。 -/
abbrev executionRecorded (record : Record) : Prop :=
  RecordedIn record.artifact (record.code.setupCommand, record.code.command, record.code.environmentVariables)
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop := Observed .parser record.code
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop := PassedToLean record.code
/-- 宣言一致の条件（Lean、A4）：Lean に渡された言語と依存ライブラリの値は、宣言した言語と依存ライブラリの値と一致する。 -/
abbrev languageMatches (record : Record) (K : DeclaredCode) : Prop :=
  AtMost record.code.language K.language ∧ AtMost K.language record.code.language ∧ List.Forall₂ (fun a b => AtMost a b ∧ AtMost b a) record.code.dependencies K.dependencies
/-- 宣言一致の条件（Lean、A4）：Lean に渡された git から入れたライブラリの取得元と commit は、宣言した取得元と commit と一致する。 -/
abbrev gitDependenciesMatch (record : Record) (K : DeclaredCode) : Prop := AtMost record.code.gitDependencies K.gitDependencies ∧ AtMost K.gitDependencies record.code.gitDependencies
/-- 宣言一致の条件（Lean、A4）：Lean に渡された実行の値は、宣言した実行の値と一致する。 -/
abbrev executionMatches (record : Record) (K : DeclaredCode) : Prop :=
  AtMost record.code.setupCommand K.setupCommand ∧ AtMost K.setupCommand record.code.setupCommand ∧ AtMost record.code.command K.command ∧ AtMost K.command record.code.command
    ∧ List.Forall₂ (fun a b => AtMost a b ∧ AtMost b a) record.code.environmentVariables K.environmentVariables
end UsesCode

/-! ### 定義 -/
/-- コードと依存ライブラリ K を使用する。 -/
abbrev UsesCode (record : Record) (K : DeclaredCode) : Prop :=
  CommitCondition record ∧ UsesCode.languageObserved record ∧ UsesCode.languageRecorded record ∧ UsesCode.executionObserved record ∧ UsesCode.executionRecorded record
  ∧ DigestMatches record ∧ UsesCode.readByParser record ∧ UsesCode.passedToLean record
  ∧ UsesCode.languageMatches record K ∧ UsesCode.gitDependenciesMatch record K ∧ UsesCode.executionMatches record K

/-! ## データセットのダウンロード -/

/-! ### 信頼性条件の定義 -/
namespace DownloadsDataset
/-- artifact への記録条件（公理、A1）：実験の前にダウンロードしたファイル（URL またはパス、ファイルのチェックサム、件数、項目）の値は、プロセスの外で観測される。 -/
abbrev observed (record : Record) : Prop := Observed .outsideProcess record.datasetDownloads
/-- artifact への記録条件（公理、A2）：実験の前にダウンロードしたファイル（URL またはパス、ファイルのチェックサム、件数、項目）の値は、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := RecordedIn record.artifact record.datasetDownloads
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop := Observed .parser record.datasetDownloads
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop := PassedToLean record.datasetDownloads
/-- 入力と出力の条件（Lean、A4）：ファイル Z の値（パス、チェックサム、件数、項目）は、Lean に渡されたダウンロードしたファイルの値のどれかと一致する。 -/
abbrev inRecord (record : Record) (Z : ObservedDatasetFile) : Prop :=
  ∃ r ∈ record.datasetDownloads, ObservedDatasetFileMatches Z r
/-- 宣言一致の条件（Lean、A4）：宣言したデータセットの URL またはパスは、Lean に渡された URL またはパスのどれかと一致する。 -/
abbrev declaredInRecord (record : Record) (X : DeclaredDataset) : Prop :=
  ∃ r ∈ record.datasetDownloads.map (·.location), AtMost X.location r ∧ AtMost r X.location
/-- 宣言一致の条件（Lean、A4）：Lean に渡されたどのダウンロードでも、URL またはパスは、宣言したデータセットの URL またはパスと一致する。 -/
abbrev onlyDeclared (record : Record) (X : DeclaredDataset) : Prop := ∀ d ∈ record.datasetDownloads, AtMost d.location X.location ∧ AtMost X.location d.location
/-- 宣言一致の条件（Lean、A4）：Lean に渡されたどのダウンロードでも、ファイルのチェックサムは、宣言したチェックサムと一致する。 -/
abbrev checksumMatches (record : Record) (X : DeclaredDataset) : Prop := ∀ d ∈ record.datasetDownloads, AtMost d.checksum X.checksum ∧ AtMost X.checksum d.checksum
/-- 宣言一致の条件（Lean、A4）：Lean に渡されたどのダウンロードでも、項目の数は、宣言した項目の数と一致する。 -/
abbrev fieldCountMatches (record : Record) (X : DeclaredDataset) : Prop :=
  ∀ d ∈ record.datasetDownloads, AtMost d.fields.length X.fields.length ∧ AtMost X.fields.length d.fields.length
/-- 宣言一致の条件（Lean、A4）：Lean に渡されたどのダウンロードでも、項目（名前、型、件数、形）のどれも、宣言した項目のどれかと一致する。 -/
abbrev fieldsMatch (record : Record) (X : DeclaredDataset) : Prop :=
  ∀ d ∈ record.datasetDownloads, ∀ u ∈ d.fields, ∃ v ∈ X.fields, FieldMatches u v
end DownloadsDataset

/-! ### 定義 -/
/-- データセット X をダウンロードし、ファイル Z を得る。 -/
abbrev DownloadsDataset (record : Record) (X : DeclaredDataset) (Z : ObservedDatasetFile) : Prop :=
  CommitCondition record ∧ DownloadsDataset.observed record ∧ DownloadsDataset.recorded record
  ∧ DigestMatches record ∧ DownloadsDataset.readByParser record ∧ DownloadsDataset.passedToLean record
  ∧ DownloadsDataset.inRecord record Z
  ∧ DownloadsDataset.declaredInRecord record X ∧ DownloadsDataset.onlyDeclared record X
  ∧ DownloadsDataset.checksumMatches record X ∧ DownloadsDataset.fieldCountMatches record X ∧ DownloadsDataset.fieldsMatch record X

/-! ## データセットの読み込み -/

/-! ### 信頼性条件の定義 -/
namespace LoadsDataset
/-- artifact への記録条件（公理、A1）：実験のプロセスの読み込み（関数の名前、引数、読み込んだファイルのチェックサム、読み込んだデータの件数、項目、値、読み書きした関数、読み書きしたファイル）の値は、OS レベルで観測される。 -/
abbrev observed (record : Record) : Prop := Observed .osLevel (record.calls, record.folderOperations, record.rows)
/-- artifact への記録条件（公理、A2）：実験のプロセスの読み込み（関数の名前、引数、読み込んだファイルのチェックサム、読み込んだデータの件数、項目、値、読み書きした関数、読み書きしたファイル）の値は、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := RecordedIn record.artifact (record.calls, record.folderOperations, record.rows)
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop := Observed .parser (record.calls, record.folderOperations, record.rows)
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop := PassedToLean (record.calls, record.folderOperations, record.rows)
/-- コードの条件（Lean、A4）：（数を宣言した場合）Lean に渡された読み込みの呼び出しの数は、宣言した数と一致する。 -/
abbrev callCountMatches (record : Record) (F : DeclaredLoad) : Prop :=
  ∀ n ∈ F.callCount.exactly?.toList, AtMost (record.callsOf F.function.name).length n ∧ AtMost n (record.callsOf F.function.name).length
/-- コードの条件（Lean、A4）：（上限を宣言した場合）Lean に渡された読み込みの呼び出しの数は、宣言した上限以下である。 -/
abbrev callCountWithinLimit (record : Record) (F : DeclaredLoad) : Prop :=
  ∀ n ∈ F.callCount.atMost?.toList, AtMost (record.callsOf F.function.name).length n
/-- コードの条件（Lean、A4）：関数 F のどの呼び出しでも、宣言した引数のどれも、Lean に渡された引数のどれかと一致する。 -/
abbrev functionMatches (record : Record) (F : DeclaredLoad) : Prop := SettingsMatch record F.function
/-- 入力と出力の条件（Lean、A4）：どの i でも、データセット Yᵢ は、ファイル Zᵢ を読んだ関数 F の呼び出しの戻り値のどれかと一致する。 -/
abbrev callMaps (record : Record) (Z : List ObservedDatasetFile) (F : DeclaredLoad) (Y : List (List ObservedValue)) : Prop :=
  ForEachIndex Z Y fun z y => ∃ r ∈
    (record.callsWhere F.function.name fun c => ∃ d ∈ c.reads, OptionMatches d.checksum (some z.checksum)).map (·.returned), List.Forall₂ ObservedValueMatches y r
/-- 入力と出力の条件（Lean、A4）：（表のファイルの場合）どの i でも、データセット Yᵢ の件数は、ファイル Zᵢ のどの項目の件数とも一致する。 -/
abbrev rowCountMatches (Z : List ObservedDatasetFile) (Y : List (List ObservedValue)) : Prop :=
  ForEachIndex Z Y fun z y => AtMost z.kind "table" ∧ AtMost "table" z.kind → ∀ field ∈ z.fields, AtMost field.count y.length ∧ AtMost y.length field.count
/-- 入力と出力の条件（Lean、A4）：（表のファイルの場合）どの i でも、データセット Yᵢ のどの値でも、項目は、ファイル Zᵢ の項目と一致する。 -/
abbrev fieldNamesMatch (Z : List ObservedDatasetFile) (Y : List (List ObservedValue)) : Prop :=
  ForEachIndex Z Y fun z y => AtMost z.kind "table" ∧ AtMost "table" z.kind → ∀ v ∈ y, AtMost v.fields (z.fields.map (·.name)) ∧ AtMost (z.fields.map (·.name)) v.fields
/-- 入力と出力の条件（Lean、A4）：どの i でも、データセット Yᵢ の値は、ファイル Zᵢ の値と一致する。 -/
abbrev valuesMatch (Z : List ObservedDatasetFile) (Y : List (List ObservedValue)) : Prop :=
  ForEachIndex Z Y fun z y => List.Forall₂ (fun v r => OptionMatches v.checksum (some r)) y z.rows
/-- 入力と出力の条件（Lean、A4）：どの i でも、Lean に渡された、ファイル Zᵢ のフォルダへの書き込みの集まりは、空の集まりと一致する。 -/
abbrev folderUnchanged (record : Record) (Z : List ObservedDatasetFile) : Prop := ∀ z ∈ Z, AtMost (record.operationsOn "write" z.folder).length 0 ∧ AtMost 0 (record.operationsOn "write" z.folder).length
/-- 宣言一致の条件（Lean、A4）：（表のファイルの場合）どのデータセット Yᵢ のどの値でも、どの名前でも、項目のうちその名前と一致するものの数は、宣言した説明変数と目的変数の項目のうちその名前と一致するものの数と一致する。 -/
abbrev fieldsDeclared (Z : List ObservedDatasetFile) (F : DeclaredLoad) (Y : List (List ObservedValue)) : Prop :=
  ForEachIndex Z Y fun z ys => AtMost z.kind "table" ∧ AtMost "table" z.kind → ∀ y ∈ ys, ∀ u ∈ y.fields ++ (F.features ++ F.targets),
      AtMost ((y.fields).countP fun v => decide (AtMost u v ∧ AtMost v u)) ((F.features ++ F.targets).countP fun v => decide (AtMost u v ∧ AtMost v u)) ∧ AtMost ((F.features ++ F.targets).countP fun v => decide (AtMost u v ∧ AtMost v u)) ((y.fields).countP fun v => decide (AtMost u v ∧ AtMost v u))
/-- リーク防止の条件（Lean、A4）：（正解が別のファイルの場合）Lean に渡された、正解のファイルを読んだ呼び出しの関数のどれも、宣言した評価指標の関数のどれかと一致する。 -/
abbrev answerReadOnlyByEvaluation (record : Record) (F : DeclaredLoad) : Prop :=
  ∀ a ∈ F.answerFile.toList,
    ∀ u ∈ (record.calls.filter fun c => decide (∃ d ∈ c.reads, AtMost d.location a ∧ AtMost a d.location)).map (·.function), ∃ v ∈ F.evaluationFunctions, AtMost u v ∧ AtMost v u
/-- ログの改変の条件（Agentのログを検証する（ログの改変の検知）、一致）：（分割の関数が無い場合）Lean に渡された、ログの改変の検知の数は、どれも 0 と一致する。 -/
abbrev testLogIntact (record : Record) (F : DeclaredLoad) : Prop := ¬ (AtMost F.testData.locations [] ∧ AtMost [] F.testData.locations) → AgentLogIntact record
/-- リーク防止の条件（Agentのログを検証する（ログの改変の検知）、A4）：（分割の関数が無い場合）Lean に渡された、実験の run の起動より後に hook が GitHub にログを足した回数は、1 以上である。 -/
abbrev testLogContinues (record : Record) (F : DeclaredLoad) : Prop := ¬ (AtMost F.testData.locations [] ∧ AtMost [] F.testData.locations) → AgentLogContinues record
/-- リーク防止の条件（Agentのログを検証する（ブラックリストとの照合）、一致）：（分割の関数が無い場合）宣言したテストデータのブラックリストのどれも、Lean に渡された、agent のログと照合したブラックリストのどれかと一致する。 -/
abbrev testBlacklistChecked (record : Record) (F : DeclaredLoad) : Prop := ¬ (AtMost F.testData.locations [] ∧ AtMost [] F.testData.locations) → BlacklistChecked record F.testData
/-- リーク防止の条件（Agentのログを検証する（ブラックリストとの照合）、一致）：（分割の関数が無い場合）Lean に渡された、ブラックリストとの照合で一致があった場所のどれも、宣言したテストデータの場所のどれとも一致しない。 -/
abbrev testDataNotViewed (record : Record) (F : DeclaredLoad) : Prop := ¬ (AtMost F.testData.locations [] ∧ AtMost [] F.testData.locations) → BlacklistNotHit record F.testData
end LoadsDataset

/-! ### 定義 -/
/-- ファイル Z を、関数 F で読み込み、データセット Y を得る。 -/
abbrev LoadsDataset (record : Record) (Z : List ObservedDatasetFile) (F : DeclaredLoad) (Y : List (List ObservedValue)) : Prop :=
  CommitCondition record ∧ LoadsDataset.observed record ∧ LoadsDataset.recorded record
  ∧ ArgumentsRead record F.function.name ∧ DigestMatches record ∧ LoadsDataset.readByParser record ∧ LoadsDataset.passedToLean record
  ∧ Specification.complete record F.function.specification ∧ Specification.codeAtLocation record F.function.specification
  ∧ Specification.typesCorrespond record F.function.specification ∧ Specification.rangesMatch record F.function.specification
  ∧ Specification.configurationInCode record F.function.specification ∧ Specification.callsInConfiguration record F.function.specification
  ∧ Specification.failuresReported record F.function.specification ∧ Specification.sideEffectsDeclared record F.function.specification
  ∧ Specification.judgedPass record F.function.specification
  ∧ LoadsDataset.callCountMatches record F ∧ LoadsDataset.callCountWithinLimit record F ∧ LoadsDataset.functionMatches record F
  ∧ LoadsDataset.callMaps record Z F Y ∧ LoadsDataset.rowCountMatches Z Y ∧ LoadsDataset.fieldNamesMatch Z Y ∧ LoadsDataset.valuesMatch Z Y
  ∧ LoadsDataset.folderUnchanged record Z ∧ LoadsDataset.fieldsDeclared Z F Y
  ∧ LoadsDataset.answerReadOnlyByEvaluation record F
  ∧ LoadsDataset.testLogIntact record F ∧ LoadsDataset.testLogContinues record F
  ∧ LoadsDataset.testBlacklistChecked record F ∧ LoadsDataset.testDataNotViewed record F

/-! ## データセットの取り出し・生成 -/

/-! ### 信頼性条件の定義 -/
namespace GeneratesDataset
/-- artifact への記録条件（公理、A1）：実験のプロセスの生成（関数の名前、引数、返したデータ、渡されたシード、使われた乱数生成器の名前）の値は、OS レベルで観測される。 -/
abbrev observed (record : Record) : Prop := Observed .osLevel record.calls
/-- artifact への記録条件（公理、A2）：実験のプロセスの生成（関数の名前、引数、返したデータ、渡されたシード、使われた乱数生成器の名前）の値は、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := RecordedIn record.artifact record.calls
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop := Observed .parser record.calls
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop := PassedToLean record.calls
/-- コードの条件（Lean、A4）：（数を宣言した場合）Lean に渡された生成の呼び出しの数は、宣言した数と一致する。 -/
abbrev callCountMatches (record : Record) (F : DeclaredGeneration) : Prop :=
  ∀ n ∈ F.callCount.exactly?.toList, AtMost (record.callsOf F.function.name).length n ∧ AtMost n (record.callsOf F.function.name).length
/-- コードの条件（Lean、A4）：（上限を宣言した場合）Lean に渡された生成の呼び出しの数は、宣言した上限以下である。 -/
abbrev callCountWithinLimit (record : Record) (F : DeclaredGeneration) : Prop :=
  ∀ n ∈ F.callCount.atMost?.toList, AtMost (record.callsOf F.function.name).length n
/-- コードの条件（Lean、A4）：関数 F のどの呼び出しでも、宣言した引数のどれも、Lean に渡された引数のどれかと一致する。 -/
abbrev functionMatches (record : Record) (F : DeclaredGeneration) : Prop := SettingsMatch record F.function
/-- 入力と出力の条件（Lean、A4）：データセット Y のどの値も、関数 F の呼び出しの戻り値のどれかと一致する。 -/
abbrev callMaps (record : Record) (F : DeclaredGeneration) (Y : List ObservedValue) : Prop :=
  ∀ y ∈ Y, ∃ r ∈ (record.callsOf F.function.name).flatMap (·.returned), ObservedValueMatches y r
/-- 宣言一致の条件（Lean、A4）：宣言したどの項目でも、件数は、データセット Y の件数と一致する。 -/
abbrev rowCountMatches (F : DeclaredGeneration) (Y : List ObservedValue) : Prop := ∀ field ∈ F.fields, AtMost field.count Y.length ∧ AtMost Y.length field.count
/-- 宣言一致の条件（Lean、A4）：データセット Y のどの値でも、項目は、宣言した項目と一致する。 -/
abbrev fieldsMatch (F : DeclaredGeneration) (Y : List ObservedValue) : Prop := ∀ y ∈ Y, AtMost y.fields (F.fields.map (·.name)) ∧ AtMost (F.fields.map (·.name)) y.fields
/-- リーク防止の条件（Lean、A4）：Lean に渡された、正解の項目を入力に受け取った呼び出しの関数のどれも、宣言した関数のどれかと一致する。 -/
abbrev answerOnlyToDeclared (record : Record) (F : DeclaredGeneration) (Y : List ObservedValue) : Prop :=
  ∀ u ∈ (record.calls.filter fun c => decide (∃ d ∈ c.inputs, (∃ y ∈ Y, ObservedValueMatches d y) ∧ ∃ a ∈ F.answerFields, ∃ f ∈ d.fields, AtMost a f ∧ AtMost f a)).map (·.function),
    ∃ v ∈ F.answerReaders, AtMost u v ∧ AtMost v u
/-- ログの改変の条件（Agentのログを検証する（ログの改変の検知）、一致）：（正解の場所を宣言した場合）Lean に渡された、ログの改変の検知の数は、どれも 0 と一致する。 -/
abbrev answerLogIntact (record : Record) (F : DeclaredGeneration) : Prop := ¬ (AtMost F.answers.locations [] ∧ AtMost [] F.answers.locations) → AgentLogIntact record
/-- リーク防止の条件（Agentのログを検証する（ログの改変の検知）、A4）：（正解の場所を宣言した場合）Lean に渡された、実験の run の起動より後に hook が GitHub にログを足した回数は、1 以上である。 -/
abbrev answerLogContinues (record : Record) (F : DeclaredGeneration) : Prop := ¬ (AtMost F.answers.locations [] ∧ AtMost [] F.answers.locations) → AgentLogContinues record
/-- リーク防止の条件（Agentのログを検証する（ブラックリストとの照合）、一致）：（正解の場所を宣言した場合）宣言したデータセット Y の正解のブラックリストのどれも、Lean に渡された、agent のログと照合したブラックリストのどれかと一致する。 -/
abbrev answerBlacklistChecked (record : Record) (F : DeclaredGeneration) : Prop := ¬ (AtMost F.answers.locations [] ∧ AtMost [] F.answers.locations) → BlacklistChecked record F.answers
/-- リーク防止の条件（Agentのログを検証する（ブラックリストとの照合）、一致）：（正解の場所を宣言した場合）Lean に渡された、ブラックリストとの照合で一致があった場所のどれも、宣言したデータセット Y の正解の場所のどれとも一致しない。 -/
abbrev answersNotViewed (record : Record) (F : DeclaredGeneration) : Prop := ¬ (AtMost F.answers.locations [] ∧ AtMost [] F.answers.locations) → BlacklistNotHit record F.answers
end GeneratesDataset

/-! ### 定義 -/
/-- 関数 F で、データセット Y を取り出す、または生成する（ライブラリの中のデータセットを取り出す場合を含む）。 -/
abbrev GeneratesDataset (record : Record) (F : DeclaredGeneration) (Y : List ObservedValue) : Prop :=
  CommitCondition record ∧ GeneratesDataset.observed record ∧ GeneratesDataset.recorded record
  ∧ ArgumentsRead record F.function.name ∧ DigestMatches record ∧ GeneratesDataset.readByParser record ∧ GeneratesDataset.passedToLean record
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
/-- artifact への記録条件（公理、A1）：実験のプロセスの相互作用（関数の名前、引数、渡された環境と入力、返した観測、渡されたシード、使われた乱数生成器の名前、呼び出しのプロセスと順番、プロセスの親子と起動・終了の順番）の値は、OS レベルで観測される。 -/
abbrev observed (record : Record) : Prop :=
  Observed .osLevel (record.calls, record.processes, record.interactionChecks)
/-- artifact への記録条件（公理、A2）：実験のプロセスの相互作用（関数の名前、引数、渡された環境と入力、返した観測、渡されたシード、使われた乱数生成器の名前、呼び出しのプロセスと順番、プロセスの親子と起動・終了の順番）の値は、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop :=
  RecordedIn record.artifact (record.calls, record.processes, record.interactionChecks)
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop :=
  Observed .parser (record.calls, record.processes, record.interactionChecks)
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop :=
  PassedToLean (record.calls, record.processes, record.interactionChecks)
/-- コードの条件（Lean、A4）：関数 F のどの呼び出しでも、宣言した引数のどれも、Lean に渡された引数のどれかと一致する。 -/
abbrev functionMatches (record : Record) (F : DeclaredInteraction) : Prop := SettingsMatch record F.function
/-- 入力と出力の条件（Lean、A4）：どの i でも、観測 Yᵢ は、環境 E のどれかと入力 Xᵢ を受け取った関数 F の呼び出しの戻り値のどれかと一致する。 -/
abbrev callMaps (record : Record) (E : List ObservedValue) (X : List (List ObservedValue)) (F : DeclaredInteraction) (Y : List (List ObservedValue)) : Prop :=
  ForEachIndex X Y fun x y => ∃ r ∈
    (record.callsWhere F.function.name fun c => (∃ e ∈ E, ∃ i ∈ c.inputs, ObservedValueMatches e i) ∧ ∀ v ∈ x, (∃ i ∈ c.inputs, ObservedValueMatches v i)).map (·.returned), List.Forall₂ ObservedValueMatches y r
/-- コードの条件（Lean、A4）：関数 F のどの呼び出しでも、Lean に渡されたどの入力の値も、宣言した範囲の下限以上、上限以下である。 -/
abbrev inputsInRanges (record : Record) (F : DeclaredInteraction) : Prop :=
  ∀ k ∈ record.interactionChecks, AtMost k.function F.function.name ∧ AtMost F.function.name k.function →
    ∀ i ∈ k.inputs, ∃ r ∈ F.inputRanges.filter fun r => decide (AtMost r.1 i.1 ∧ AtMost i.1 r.1), AtMost r.2.1 i.2 ∧ AtMost i.2 r.2.2
/-- リーク防止の条件（Lean、A4）：観測 Y のどの値でも、項目のどれも、宣言した観測の項目のどれかと一致する。 -/
abbrev observedFieldsOnly (F : DeclaredInteraction) (Y : List (List ObservedValue)) : Prop :=
  ∀ ys ∈ Y, ∀ y ∈ ys, ∀ u ∈ y.fields, ∃ v ∈ F.observedFields, AtMost u v ∧ AtMost v u
/-- コードの条件（Lean、A4）：どの環境でも、Lean に渡された呼び出しの数は、宣言した上限以下である。 -/
abbrev callsWithinLimit (record : Record) (E : List ObservedValue) (F : DeclaredInteraction) : Prop :=
  ∀ e ∈ E, AtMost (record.interactionChecks.filter fun k => decide (AtMost k.function F.function.name ∧ AtMost F.function.name k.function ∧ OptionMatches e.checksum (some k.environment))).length F.callLimit
/-- 入力と出力の条件（Lean、A4）：どの系列でも、関数 F のどの 2 つの呼び出しでも、環境 E のどの値も、一方が受け取ったもののどれかと一致するときに限り、もう一方が受け取ったもののどれかと一致する。 -/
abbrev oneEnvironmentPerSeries (record : Record) (E : List ObservedValue) (F : DeclaredInteraction) : Prop :=
  ∀ s ∈ record.series, ∀ c ∈ s, ∀ c' ∈ s, AtMost c.function F.function.name ∧ AtMost F.function.name c.function → AtMost c'.function F.function.name ∧ AtMost F.function.name c'.function →
    ∀ e ∈ E, ((∃ i ∈ c.inputs, ObservedValueMatches e i) ↔ ∃ i ∈ c'.inputs, ObservedValueMatches e i)
/-- 入力と出力の条件（Lean、A4）：どの環境でも、関数 F の呼び出しがある系列の数は、1 以下である。 -/
abbrev oneSeriesPerEnvironment (record : Record) (E : List ObservedValue) (F : DeclaredInteraction) : Prop :=
  ∀ e ∈ E, AtMost (record.series.filter fun s => s.any fun c => decide (AtMost c.function F.function.name ∧ AtMost F.function.name c.function ∧ ∃ i ∈ c.inputs, ObservedValueMatches e i)).length 1
end InteractsWithEnvironment

/-! ### 定義 -/
/-- 環境 E に、関数 F で入力 X を渡し、観測 Y を得る。 -/
abbrev InteractsWithEnvironment (record : Record) (E : List ObservedValue) (X : List (List ObservedValue)) (F : DeclaredInteraction) (Y : List (List ObservedValue)) : Prop :=
  CommitCondition record ∧ InteractsWithEnvironment.observed record ∧ InteractsWithEnvironment.recorded record
  ∧ ArgumentsRead record F.function.name ∧ DigestMatches record ∧ InteractsWithEnvironment.readByParser record ∧ InteractsWithEnvironment.passedToLean record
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
/-- artifact への記録条件（公理、A1）：実験のプロセスの統計量の計算（関数の名前、引数、渡されたデータ、返した統計量）の値は、OS レベルで観測される。 -/
abbrev observed (record : Record) : Prop := Observed .osLevel record.calls
/-- artifact への記録条件（公理、A2）：実験のプロセスの統計量の計算（関数の名前、引数、渡されたデータ、返した統計量）の値は、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := RecordedIn record.artifact record.calls
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop := Observed .parser record.calls
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop := PassedToLean record.calls
/-- コードの条件（Lean、A4）：関数 F のどの呼び出しでも、宣言した引数のどれも、Lean に渡された引数のどれかと一致する。 -/
abbrev functionMatches (record : Record) (F : DeclaredStatisticsComputation) : Prop := SettingsMatch record F.function
/-- 入力と出力の条件（Lean、A4）：どの i でも、統計量 Sᵢ は、データセット Xᵢ を受け取った関数 F の呼び出しの戻り値のどれかと一致する。 -/
abbrev callMaps (record : Record) (X : List (List ObservedValue)) (F : DeclaredStatisticsComputation) (S : List (List ObservedValue)) : Prop :=
  ForEachIndex X S fun x s => ∃ r ∈
    (record.callsWhere F.function.name fun c => ∀ v ∈ x, (∃ i ∈ c.inputs, ObservedValueMatches v i)).map (·.returned), List.Forall₂ ObservedValueMatches s r
/-- リーク防止の条件（Lean、A4）：関数 F のどの呼び出しでも、どれか 1 つのデータセット Xᵢ で、Lean に渡された、渡されたデータのどれも、Xᵢ のどれかと一致する。 -/
abbrev onlyInputData (record : Record) (X : List (List ObservedValue)) (F : DeclaredStatisticsComputation) : Prop :=
  ∀ c ∈ record.callsOf F.function.name, ∃ xs ∈ X, ∀ u ∈ c.inputs, ∃ v ∈ xs, ObservedValueMatches u v
end ComputesStatistics

/-! ### 定義 -/
/-- データセット X から、関数 F で、前処理の統計量 S を計算する。 -/
abbrev ComputesStatistics (record : Record) (X : List (List ObservedValue)) (F : DeclaredStatisticsComputation) (S : List (List ObservedValue)) : Prop :=
  CommitCondition record ∧ ComputesStatistics.observed record ∧ ComputesStatistics.recorded record
  ∧ ArgumentsRead record F.function.name ∧ DigestMatches record ∧ ComputesStatistics.readByParser record ∧ ComputesStatistics.passedToLean record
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
/-- artifact への記録条件（公理、A1）：実験のプロセスの前処理（関数の名前、引数、渡されたデータ、渡された統計量、返したデータ、渡されたシード、使われた乱数生成器の名前）の値は、OS レベルで観測される。 -/
abbrev observed (record : Record) : Prop := Observed .osLevel record.calls
/-- artifact への記録条件（公理、A2）：実験のプロセスの前処理（関数の名前、引数、渡されたデータ、渡された統計量、返したデータ、渡されたシード、使われた乱数生成器の名前）の値は、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := RecordedIn record.artifact record.calls
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop := Observed .parser record.calls
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop := PassedToLean record.calls
/-- コードの条件（Lean、A4）：（数を宣言した場合）Lean に渡された前処理の呼び出しの数は、宣言した数と一致する。 -/
abbrev callCountMatches (record : Record) (F : DeclaredPreprocess) : Prop :=
  ∀ n ∈ F.callCount.exactly?.toList, AtMost (record.callsOf F.function.name).length n ∧ AtMost n (record.callsOf F.function.name).length
/-- コードの条件（Lean、A4）：（上限を宣言した場合）Lean に渡された前処理の呼び出しの数は、宣言した上限以下である。 -/
abbrev callCountWithinLimit (record : Record) (F : DeclaredPreprocess) : Prop :=
  ∀ n ∈ F.callCount.atMost?.toList, AtMost (record.callsOf F.function.name).length n
/-- コードの条件（Lean、A4）：関数 F のどの呼び出しでも、宣言した引数のどれも、Lean に渡された引数のどれかと一致する。 -/
abbrev functionMatches (record : Record) (F : DeclaredPreprocess) : Prop := SettingsMatch record F.function
/-- 入力と出力の条件（Lean、A4）：どの i でも、データセット Yᵢ は、データセット Xᵢ と統計量 Sᵢ を受け取った関数 F の呼び出しの戻り値のどれかと一致する。 -/
abbrev callMaps (record : Record) (X S : List (List ObservedValue)) (F : DeclaredPreprocess) (Y : List (List ObservedValue)) : Prop :=
  ForEachIndex₃ X S Y fun x s y => ∃ r ∈
    (record.callsWhere F.function.name fun c => (∀ v ∈ x, (∃ i ∈ c.inputs, ObservedValueMatches v i)) ∧ ∀ v ∈ s, (∃ i ∈ c.inputs, ObservedValueMatches v i)).map (·.returned), List.Forall₂ ObservedValueMatches y r
end Preprocesses

/-! ### 定義 -/
/-- データセット X を、統計量 S を使い、関数 F で前処理し、データセット Y を得る（統計量を使わない前処理では、Sᵢ は空）。 -/
abbrev Preprocesses (record : Record) (X S : List (List ObservedValue)) (F : DeclaredPreprocess) (Y : List (List ObservedValue)) : Prop :=
  CommitCondition record ∧ Preprocesses.observed record ∧ Preprocesses.recorded record
  ∧ ArgumentsRead record F.function.name ∧ DigestMatches record ∧ Preprocesses.readByParser record ∧ Preprocesses.passedToLean record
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
/-- artifact への記録条件（公理、A1）：実験のプロセスの分割（関数の名前、引数、渡されたデータ、返したデータ、渡されたシード、使われた乱数生成器の名前）の値は、OS レベルで観測される。 -/
abbrev observed (record : Record) : Prop := Observed .osLevel (record.calls, record.rows)
/-- artifact への記録条件（公理、A2）：実験のプロセスの分割（関数の名前、引数、渡されたデータ、返したデータ、渡されたシード、使われた乱数生成器の名前）の値は、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := RecordedIn record.artifact (record.calls, record.rows)
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop := Observed .parser (record.calls, record.rows)
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop := PassedToLean (record.calls, record.rows)
/-- コードの条件（Lean、A4）：（数を宣言した場合）Lean に渡された分割の呼び出しの数は、宣言した数と一致する。 -/
abbrev callCountMatches (record : Record) (F : DeclaredSplit) : Prop :=
  ∀ n ∈ F.callCount.exactly?.toList, AtMost (record.callsOf F.function.name).length n ∧ AtMost n (record.callsOf F.function.name).length
/-- コードの条件（Lean、A4）：（上限を宣言した場合）Lean に渡された分割の呼び出しの数は、宣言した上限以下である。 -/
abbrev callCountWithinLimit (record : Record) (F : DeclaredSplit) : Prop :=
  ∀ n ∈ F.callCount.atMost?.toList, AtMost (record.callsOf F.function.name).length n
/-- コードの条件（Lean、A4）：関数 F のどの呼び出しでも、宣言した引数のどれも、Lean に渡された引数のどれかと一致する。 -/
abbrev functionMatches (record : Record) (F : DeclaredSplit) : Prop := SettingsMatch record F.function
/-- コードの条件（Lean、A4）：どの i でも、Lean に渡された分割の出力 Y₁ᵢ と Y₂ᵢ の行のどれも、入力 Xᵢ の行のどれかと一致する。 -/
abbrev outputRowsFromInput (record : Record) (X Y₁ Y₂ : List (List ObservedValue)) : Prop :=
  ForEachIndex₃ X Y₁ Y₂ fun x y₁ y₂ => ∀ u ∈ record.rowsOf (y₁ ++ y₂), ∃ v ∈ record.rowsOf x, AtMost u v ∧ AtMost v u
/-- コードの条件（Lean、A4）：どの i でも、Lean に渡された分割の出力 Y₁ᵢ と Y₂ᵢ の件数は、それぞれ宣言した件数（訓練データ、テストデータ）と一致する。 -/
abbrev countsMatch (record : Record) (F : DeclaredSplit) (Y₁ Y₂ : List (List ObservedValue)) : Prop :=
  ForEachIndex Y₁ Y₂ fun y₁ y₂ => AtMost (record.rowsOf y₁).length F.trainCount ∧ AtMost F.trainCount (record.rowsOf y₁).length ∧ AtMost (record.rowsOf y₂).length F.testCount ∧ AtMost F.testCount (record.rowsOf y₂).length
/-- 入力と出力の条件（Lean、A4）：どの i でも、訓練データ Y₁ᵢ とテストデータ Y₂ᵢ は、データセット Xᵢ を受け取った関数 F の呼び出しの戻り値のどれかと一致する。 -/
abbrev callMaps (record : Record) (X : List (List ObservedValue)) (F : DeclaredSplit) (Y₁ Y₂ : List (List ObservedValue)) : Prop :=
  ForEachIndex₃ X Y₁ Y₂ fun x y₁ y₂ => ∃ r ∈
    (record.callsWhere F.function.name fun c => ∀ v ∈ x, (∃ i ∈ c.inputs, ObservedValueMatches v i)).map (·.returned), List.Forall₂ ObservedValueMatches (y₁ ++ y₂) r
/-- リーク防止の条件（Lean、A4）：どの i でも、Lean に渡された分割の出力 Y₁ᵢ の行のどれも、分割の出力 Y₂ᵢ の行のどれとも一致しない。 -/
abbrev noOverlap (record : Record) (Y₁ Y₂ : List (List ObservedValue)) : Prop :=
  ForEachIndex Y₁ Y₂ fun y₁ y₂ => ∀ u ∈ record.rowsOf y₁, ∀ v ∈ record.rowsOf y₂, ¬ (AtMost u v ∧ AtMost v u)
/-- リーク防止の条件（Agentのログを検証する（ブラックリストとの照合）、A4）：宣言したテストデータの場所の数は、1 以上である。 -/
abbrev testDataDeclared (F : DeclaredSplit) : Prop := AtMost 1 F.testData.locations.length
/-- チェリーピックの条件（Lean、A4）：どの i でも、どの行でも、Lean に渡された分割の出力 Y₁ᵢ と Y₂ᵢ を合わせた行のうちその行と一致するものの数は、入力 Xᵢ の行のうちその行と一致するものの数と一致する。 -/
abbrev allRowsUsed (record : Record) (X Y₁ Y₂ : List (List ObservedValue)) : Prop :=
  ForEachIndex₃ X Y₁ Y₂ fun x y₁ y₂ => ∀ u ∈ record.rowsOf (y₁ ++ y₂) ++ record.rowsOf x,
      AtMost ((record.rowsOf (y₁ ++ y₂)).countP fun v => decide (AtMost u v ∧ AtMost v u)) ((record.rowsOf x).countP fun v => decide (AtMost u v ∧ AtMost v u)) ∧ AtMost ((record.rowsOf x).countP fun v => decide (AtMost u v ∧ AtMost v u)) ((record.rowsOf (y₁ ++ y₂)).countP fun v => decide (AtMost u v ∧ AtMost v u))
end Splits

/-! ### 定義 -/
/-- データセット X を、関数 F で分割し、訓練データ Y₁ とテストデータ Y₂ を得る。 -/
abbrev Splits (record : Record) (X : List (List ObservedValue)) (F : DeclaredSplit) (Y₁ Y₂ : List (List ObservedValue)) : Prop :=
  CommitCondition record ∧ Splits.observed record ∧ Splits.recorded record
  ∧ ArgumentsRead record F.function.name ∧ DigestMatches record ∧ Splits.readByParser record ∧ Splits.passedToLean record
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
/-- artifact への記録条件（公理、A1）：実験の前にダウンロードしたモデルのファイル（URL またはパス（識別子、revision）、ファイルのチェックサム）の値は、プロセスの外で観測される。 -/
abbrev observed (record : Record) : Prop := Observed .outsideProcess record.modelDownloads
/-- artifact への記録条件（公理、A2）：実験の前にダウンロードしたモデルのファイル（URL またはパス（識別子、revision）、ファイルのチェックサム）の値は、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := RecordedIn record.artifact record.modelDownloads
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop := Observed .parser record.modelDownloads
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop := PassedToLean record.modelDownloads
/-- 入力と出力の条件（Lean、A4）：ファイル Z の値（パス、チェックサム）は、Lean に渡されたダウンロードしたモデルのファイルの値のどれかと一致する。 -/
abbrev inRecord (record : Record) (Z : ObservedFile) : Prop := ∃ r ∈ record.modelDownloads, ObservedFileMatches Z r
/-- 宣言一致の条件（Lean、A4）：宣言したモデルの重みの URL またはパス（識別子、revision）は、Lean に渡された URL またはパスのどれかと一致する。 -/
abbrev declaredInRecord (record : Record) (M : DeclaredModel) : Prop :=
  ∃ r ∈ record.modelDownloads.map (·.location), AtMost M.location r ∧ AtMost r M.location
/-- 宣言一致の条件（Lean、A4）：宣言した場所からのどのダウンロードでも、Lean に渡されたモデルのファイルのチェックサムは、宣言したチェックサムと一致する。 -/
abbrev checksumMatches (record : Record) (M : DeclaredModel) : Prop :=
  ∀ d ∈ record.modelDownloads, AtMost d.location M.location ∧ AtMost M.location d.location → AtMost d.checksum M.checksum ∧ AtMost M.checksum d.checksum
end DownloadsModel

/-! ### 定義 -/
/-- モデル M をダウンロードし、ファイル Z を得る。 -/
abbrev DownloadsModel (record : Record) (M : DeclaredModel) (Z : ObservedFile) : Prop :=
  CommitCondition record ∧ DownloadsModel.observed record ∧ DownloadsModel.recorded record
  ∧ DigestMatches record ∧ DownloadsModel.readByParser record ∧ DownloadsModel.passedToLean record
  ∧ DownloadsModel.inRecord record Z ∧ DownloadsModel.declaredInRecord record M ∧ DownloadsModel.checksumMatches record M

/-! ## モデルの初期化 -/

/-! ### 信頼性条件の定義 -/
namespace InitializesModel
/-- artifact への記録条件（公理、A1）：実験のプロセスの初期化（関数の名前、引数、読み込んだ重みのチェックサム、返したモデルの構造、渡されたシード、使われた乱数生成器の名前）の値は、OS レベルで観測される。 -/
abbrev observed (record : Record) : Prop := Observed .osLevel (record.calls, record.modelStructures)
/-- artifact への記録条件（公理、A2）：実験のプロセスの初期化（関数の名前、引数、読み込んだ重みのチェックサム、返したモデルの構造、渡されたシード、使われた乱数生成器の名前）の値は、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := RecordedIn record.artifact (record.calls, record.modelStructures)
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop := Observed .parser (record.calls, record.modelStructures)
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop := PassedToLean (record.calls, record.modelStructures)
/-- コードの条件（Lean、A4）：関数 F のどの呼び出しでも、宣言した引数のどれも、Lean に渡された引数のどれかと一致する。 -/
abbrev functionMatches (record : Record) (F : DeclaredInitialize) : Prop := SettingsMatch record F.function
/-- 入力と出力の条件（Lean、A4）：どの i でも、モデル Mᵢ は、（重みを読む場合は）重みのファイル Zᵢ を読んだ関数 F の呼び出しの戻り値のどれかと一致する。 -/
abbrev callMaps (record : Record) (F : DeclaredInitialize) (Z : List (Option ObservedFile)) (M : List ObservedValue) : Prop :=
  ForEachIndex Z M fun z m => ∃ r ∈
    (record.callsWhere F.function.name fun c => ∀ w ∈ z.toList, ∃ d ∈ c.reads, OptionMatches d.checksum (some w.checksum)).flatMap (·.returned), ObservedValueMatches m r
/-- 宣言一致の条件（Lean、A4）：どのモデル Mᵢ でも、Lean に渡されたモデルの構造（層の種類と大きさ）は、宣言した構造と一致する。 -/
abbrev layersMatch (record : Record) (F : DeclaredInitialize) (M : List ObservedValue) : Prop :=
  ∀ m ∈ M, List.Forall₂ (List.Forall₂ LayerMatches) (valuesAt record.modelStructures m.key) [F.layers]
end InitializesModel

/-! ### 定義 -/
/-- 関数 F でモデルを初期化し、モデル M を得る（重みを読む場合は、ファイル Z から）。 -/
abbrev InitializesModel (record : Record) (F : DeclaredInitialize) (Z : List (Option ObservedFile)) (M : List ObservedValue) : Prop :=
  CommitCondition record ∧ InitializesModel.observed record ∧ InitializesModel.recorded record
  ∧ ArgumentsRead record F.function.name ∧ DigestMatches record ∧ InitializesModel.readByParser record ∧ InitializesModel.passedToLean record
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
/-- artifact への記録条件（公理、A1）：実験のプロセスの学習（関数の名前、引数（設定値）、渡されたモデル、渡されたデータ、エポックごとの入力の行、繰り返した回数、渡されたシード、使われた乱数生成器の名前）の値は、OS レベルで観測される。 -/
abbrev observed (record : Record) : Prop := Observed .osLevel (record.calls, record.trainingChecks)
/-- artifact への記録条件（公理、A2）：実験のプロセスの学習（関数の名前、引数（設定値）、渡されたモデル、渡されたデータ、エポックごとの入力の行、繰り返した回数、渡されたシード、使われた乱数生成器の名前）の値は、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := RecordedIn record.artifact (record.calls, record.trainingChecks)
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop := Observed .parser (record.calls, record.trainingChecks)
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop := PassedToLean (record.calls, record.trainingChecks)
/-- コードの条件（Lean、A4）：関数 F のどの呼び出しでも、設定値 θ の引数のどれも、Lean に渡された引数のどれかと一致する。 -/
abbrev settingsMatch (record : Record) (F : DeclaredTraining) (θ : DeclaredTrainingSettings) : Prop :=
  ∀ c ∈ record.callsOf F.function.name, ∀ u ∈ θ.settings, ∃ v ∈ c.settings, AtMost u v ∧ AtMost v u
/-- コードの条件（Lean、A4）：（設定値をその場で生成する探索の場合）どの試行でも、Lean に渡された引数（設定値）は、宣言した範囲の下限以上、上限以下である。 -/
abbrev settingsInRanges (record : Record) (F : DeclaredTraining) (θ : DeclaredTrainingSettings) : Prop :=
  ∀ ranges ∈ θ.ranges.toList, ∀ c ∈ record.callsOf F.function.name, ∀ r ∈ ranges,
    ∃ v ∈ valuesAt c.numericSettings r.1, AtMost r.2.1 v ∧ AtMost v r.2.2
/-- 入力と出力の条件（Lean、A4）：どの i でも、モデル M′ᵢ は、モデル Mᵢ とデータ Dᵢ を受け取った関数 F の呼び出しの戻り値のどれかと一致する。 -/
abbrev callMaps (record : Record) (M : List ObservedValue) (D : List (List ObservedValue)) (F : DeclaredTraining) (M' : List ObservedValue) : Prop :=
  ForEachIndex₃ M D M' fun m d m' => ∃ r ∈
    (record.callsWhere F.function.name fun c => (∃ i ∈ c.inputs, ObservedValueMatches m i) ∧ ∀ v ∈ d, (∃ i ∈ c.inputs, ObservedValueMatches v i)).flatMap (·.returned), ObservedValueMatches m' r
/-- リーク防止の条件（Lean、A4）：関数 F のどの呼び出しでも、どれか 1 つのモデル Mᵢ とデータ Dᵢ で、Lean に渡された、渡されたもののどれも、Mᵢ と Dᵢ を合わせたもののどれかと一致する。 -/
abbrev onlyInputData (record : Record) (M : List ObservedValue) (D : List (List ObservedValue)) (F : DeclaredTraining) : Prop :=
  ∀ c ∈ record.callsOf F.function.name, ∃ p ∈ M.zip D, ∀ u ∈ c.inputs, ∃ v ∈ p.1 :: p.2, ObservedValueMatches u v
/-- チェリーピックの条件（Lean、A4）：（数を宣言した場合）関数 F のどの呼び出しでも、Lean に渡された学習の繰り返しの回数は、宣言したエポック数と一致する。 -/
abbrev epochCountMatches (record : Record) (F : DeclaredTraining) (θ : DeclaredTrainingSettings) : Prop :=
  ∀ k ∈ record.trainingChecks, AtMost k.function F.function.name ∧ AtMost F.function.name k.function → ∀ n ∈ θ.epochs.exactly?.toList, AtMost k.epochRows.length n ∧ AtMost n k.epochRows.length
/-- チェリーピックの条件（Lean、A4）：（上限を宣言した場合）関数 F のどの呼び出しでも、Lean に渡された学習の繰り返しの回数は、宣言した上限以下である。 -/
abbrev epochCountWithinLimit (record : Record) (F : DeclaredTraining) (θ : DeclaredTrainingSettings) : Prop :=
  ∀ k ∈ record.trainingChecks, AtMost k.function F.function.name ∧ AtMost F.function.name k.function → ∀ n ∈ θ.epochs.atMost?.toList, AtMost k.epochRows.length n
/-- チェリーピックの条件（Lean、A4）：関数 F のどの呼び出しでも、どれか 1 つのデータ Dᵢ で、Lean に渡された学習のデータ（値の鍵）のどれも、Dᵢ の鍵のどれかと一致する。 -/
abbrev epochDataDeclared (record : Record) (D : List (List ObservedValue)) (F : DeclaredTraining) : Prop :=
  ∀ k ∈ record.trainingChecks, AtMost k.function F.function.name ∧ AtMost F.function.name k.function → ∃ ds ∈ D, ∀ u ∈ k.data, ∃ v ∈ ds, AtMost u v.key ∧ AtMost v.key u
/-- チェリーピックの条件（Lean、A4）：どの呼び出しのどのエポックでも、どの行でも、Lean に渡された学習の入力の行のうちその行と一致するものの数は、その呼び出しのデータの行のうちその行と一致するものの数と一致する。 -/
abbrev epochRowsMatch (record : Record) (F : DeclaredTraining) : Prop :=
  ∀ k ∈ record.trainingChecks, AtMost k.function F.function.name ∧ AtMost F.function.name k.function → ∀ e ∈ k.epochRows, 
    SameRows e (record.rowsOfKeys k.data)
end Trains

/-! ### 定義 -/
/-- モデル M を、データ D で、関数 F（設定値 θ）で学習し、モデル M′ を得る。 -/
abbrev Trains (record : Record) (M : List ObservedValue) (D : List (List ObservedValue)) (F : DeclaredTraining) (θ : DeclaredTrainingSettings) (M' : List ObservedValue) : Prop :=
  CommitCondition record ∧ Trains.observed record ∧ Trains.recorded record
  ∧ ArgumentsRead record F.function.name ∧ DigestMatches record ∧ Trains.readByParser record ∧ Trains.passedToLean record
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
/-- artifact への記録条件（公理、A1）：実験のプロセスの選択（関数の名前、引数（設定値）、実行された試行、渡された試行、渡されたデータ、選ばれた試行）の値は、OS レベルで観測される。 -/
abbrev observed (record : Record) : Prop := Observed .osLevel (record.calls, record.trialScores)
/-- artifact への記録条件（公理、A2）：実験のプロセスの選択（関数の名前、引数（設定値）、実行された試行、渡された試行、渡されたデータ、選ばれた試行）の値は、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := RecordedIn record.artifact (record.calls, record.trialScores)
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop := Observed .parser (record.calls, record.trialScores)
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop := PassedToLean (record.calls, record.trialScores)
/-- コードの条件（Lean、A4）：関数 F のどの呼び出しでも、宣言した引数（設定値）のどれも、Lean に渡された引数（設定値）のどれかと一致する。 -/
abbrev functionMatches (record : Record) (F : DeclaredSelection) : Prop := SettingsMatch record F.function
/-- コードの条件（Lean、A4）：どの i でも、Lean に渡された選択の出力の試行 Mᵢ は、入力の試行 Θᵢ のどれかと一致する。 -/
abbrev selectedFromTrials (Θ : List (List ObservedValue)) (M : List ObservedValue) : Prop :=
  ForEachIndex Θ M fun ts m => ∃ r ∈ ts, ObservedValueMatches m r
/-- コードの条件（Lean、A4）：どの i でも、入力の試行 Θᵢ の場所のどれも、Lean に渡された、評価値のある試行の場所のどれかと一致する。 -/
abbrev trialsScored (record : Record) (Θ : List (List ObservedValue)) (M : List ObservedValue) : Prop :=
  ForEachIndex Θ M fun ts _ => ∀ u ∈ ts.map (·.location), ∃ v ∈ record.trialScores.map (·.1), AtMost u v ∧ AtMost v u
/-- コードの条件（Lean、A4）：（大きいほどよい基準の場合）どの i でも、Lean に渡された入力の試行 Θᵢ のどの評価値も、出力の試行 Mᵢ の評価値以下である。 -/
abbrev bestByMaximum (record : Record) (Θ : List (List ObservedValue)) (F : DeclaredSelection) (M : List ObservedValue) : Prop :=
  AtMost F.maximize true ∧ AtMost true F.maximize → ForEachIndex Θ M fun ts m =>
    ∀ s ∈ valuesAt record.trialScores m.location, ∀ t ∈ ts, ∀ u ∈ valuesAt record.trialScores t.location, AtMost u s
/-- コードの条件（Lean、A4）：（小さいほどよい基準の場合）どの i でも、Lean に渡された出力の試行 Mᵢ の評価値は、入力の試行 Θᵢ のどの評価値以下でもある。 -/
abbrev bestByMinimum (record : Record) (Θ : List (List ObservedValue)) (F : DeclaredSelection) (M : List ObservedValue) : Prop :=
  AtMost F.maximize false ∧ AtMost false F.maximize → ForEachIndex Θ M fun ts m =>
    ∀ s ∈ valuesAt record.trialScores m.location, ∀ t ∈ ts, ∀ u ∈ valuesAt record.trialScores t.location, AtMost s u
/-- 入力と出力の条件（Lean、A4）：どの i でも、モデル Mᵢ は、試行の集まり Θᵢ を受け取った関数 F の呼び出しの戻り値のどれかと一致する。 -/
abbrev callMaps (record : Record) (Θ : List (List ObservedValue)) (F : DeclaredSelection) (M : List ObservedValue) : Prop :=
  ForEachIndex Θ M fun ts m => ∃ r ∈
    (record.callsWhere F.function.name fun c => ∀ t ∈ ts, (∃ i ∈ c.inputs, ObservedValueMatches t i)).flatMap (·.returned), ObservedValueMatches m r
/-- リーク防止の条件（Lean、A4）：関数 F のどの呼び出しでも、どれか 1 つの試行の集まり Θᵢ で、Lean に渡された、渡されたもののどれも、Θᵢ のどれかと一致する。 -/
abbrev onlyTrials (record : Record) (Θ : List (List ObservedValue)) (F : DeclaredSelection) : Prop :=
  ∀ c ∈ record.callsOf F.function.name, ∃ ts ∈ Θ, ∀ u ∈ c.inputs, ∃ v ∈ ts, ObservedValueMatches u v
/-- チェリーピックの条件（Lean、A4）：（数を宣言した場合）Lean に渡された試行の実行の回数は、宣言した試行の回数と一致する。 -/
abbrev trialCountMatches (record : Record) (F : DeclaredSelection) : Prop :=
  ∀ n ∈ F.trialCount.exactly?.toList, AtMost (record.callsOf F.trialFunction).length n ∧ AtMost n (record.callsOf F.trialFunction).length
/-- チェリーピックの条件（Lean、A4）：（上限を宣言した場合）Lean に渡された試行の実行の回数は、宣言した上限以下である。 -/
abbrev trialCountWithinLimit (record : Record) (F : DeclaredSelection) : Prop :=
  ∀ n ∈ F.trialCount.atMost?.toList, AtMost (record.callsOf F.trialFunction).length n
/-- チェリーピックの条件（Lean、A4）：Lean に渡された、本番の run で実行された試行の数は、失敗したものも含めて、試行の集まり Θ の試行の数の合計と一致する。 -/
abbrev trialCountMatchesTrials (record : Record) (Θ : List (List ObservedValue)) (F : DeclaredSelection) : Prop :=
  AtMost (record.callsOf F.trialFunction).length (Θ.map List.length).sum ∧ AtMost (Θ.map List.length).sum (record.callsOf F.trialFunction).length
/-- チェリーピックの条件（Lean、A4）：Lean に渡された、本番の run で実行された試行のどれも、失敗したものも含めて、試行の集まり Θ を合わせたもののどれかと一致する。 -/
abbrev trialsPassed (record : Record) (Θ : List (List ObservedValue)) (F : DeclaredSelection) : Prop :=
  ∀ u ∈ (record.callsOf F.trialFunction).flatMap (·.returned), ∃ v ∈ Θ.flatten, ObservedValueMatches u v
end SelectsModel

/-! ### 定義 -/
/-- 試行の集まり Θ から、関数 F でモデルを選択し、モデル M を得る。 -/
abbrev SelectsModel (record : Record) (Θ : List (List ObservedValue)) (F : DeclaredSelection) (M : List ObservedValue) : Prop :=
  CommitCondition record ∧ SelectsModel.observed record ∧ SelectsModel.recorded record
  ∧ ArgumentsRead record F.function.name ∧ DigestMatches record ∧ SelectsModel.readByParser record ∧ SelectsModel.passedToLean record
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
/-- artifact への記録条件（公理、A1）：実験のプロセスの統合（関数の名前、引数、渡されたモデル、返したモデル）の値は、OS レベルで観測される。 -/
abbrev observed (record : Record) : Prop := Observed .osLevel record.calls
/-- artifact への記録条件（公理、A2）：実験のプロセスの統合（関数の名前、引数、渡されたモデル、返したモデル）の値は、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := RecordedIn record.artifact record.calls
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop := Observed .parser record.calls
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop := PassedToLean record.calls
/-- コードの条件（Lean、A4）：関数 F のどの呼び出しでも、宣言した引数のどれも、Lean に渡された引数のどれかと一致する。 -/
abbrev functionMatches (record : Record) (F : DeclaredCombination) : Prop := SettingsMatch record F.function
/-- 入力と出力の条件（Lean、A4）：どの i でも、モデル Mᵢ は、モデルの集まり Θᵢ を受け取った関数 F の呼び出しの戻り値のどれかと一致する。 -/
abbrev callMaps (record : Record) (Θ : List (List ObservedValue)) (F : DeclaredCombination) (M : List ObservedValue) : Prop :=
  ForEachIndex Θ M fun ts m => ∃ r ∈
    (record.callsWhere F.function.name fun c => ∀ t ∈ ts, (∃ i ∈ c.inputs, ObservedValueMatches t i)).flatMap (·.returned), ObservedValueMatches m r
/-- リーク防止の条件（Lean、A4）：関数 F のどの呼び出しでも、どれか 1 つのモデルの集まり Θᵢ で、Lean に渡された、渡されたもののどれも、Θᵢ のどれかと一致する。 -/
abbrev onlyModels (record : Record) (Θ : List (List ObservedValue)) (F : DeclaredCombination) : Prop :=
  ∀ c ∈ record.callsOf F.function.name, ∃ ts ∈ Θ, ∀ u ∈ c.inputs, ∃ v ∈ ts, ObservedValueMatches u v
/-- 宣言一致の条件（Lean、A4）：どの i でも、モデルの集まり Θᵢ のモデルの数は、宣言した数と一致する。 -/
abbrev modelCountMatches (F : DeclaredCombination) (Θ : List (List ObservedValue)) : Prop := ∀ ts ∈ Θ, AtMost ts.length F.modelCount ∧ AtMost F.modelCount ts.length
end CombinesModels

/-! ### 定義 -/
/-- モデルの集まり Θ を、関数 F で統合し、モデル M を得る。 -/
abbrev CombinesModels (record : Record) (Θ : List (List ObservedValue)) (F : DeclaredCombination) (M : List ObservedValue) : Prop :=
  CommitCondition record ∧ CombinesModels.observed record ∧ CombinesModels.recorded record
  ∧ ArgumentsRead record F.function.name ∧ DigestMatches record ∧ CombinesModels.readByParser record ∧ CombinesModels.passedToLean record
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
/-- artifact への記録条件（公理、A1）：実験のプロセスの保存と読み込み（関数の名前、引数（保存先のパス）、渡されたモデル、呼ばれた時点、読み込んだファイル、返したモデル）の値は、OS レベルで観測される。 -/
abbrev observed (record : Record) : Prop := Observed .osLevel (record.calls, record.saveEpochs)
/-- artifact への記録条件（公理、A2）：実験のプロセスの保存と読み込み（関数の名前、引数（保存先のパス）、渡されたモデル、呼ばれた時点、読み込んだファイル、返したモデル）の値は、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := RecordedIn record.artifact (record.calls, record.saveEpochs)
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop := Observed .parser (record.calls, record.saveEpochs)
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop := PassedToLean (record.calls, record.saveEpochs)
/-- コードの条件（Lean、A4）：関数 F の保存のどの呼び出しでも、宣言した引数（保存先のパス）のどれも、Lean に渡された引数のどれかと一致する。 -/
abbrev functionMatches (record : Record) (F : DeclaredSaveLoad) : Prop := SettingsMatch record F.save
/-- 入力と出力の条件（Lean、A4）：宣言した保存先のパスは、モデル M を受け取った関数 F の保存の呼び出しが書き込んだファイルの場所のどれかと一致する。 -/
abbrev saveMaps (record : Record) (M : ObservedValue) (F : DeclaredSaveLoad) : Prop :=
  ∃ r ∈ ((record.callsWhere F.save.name fun c => (∃ i ∈ c.inputs, ObservedValueMatches M i)).flatMap (·.writes)).map (·.location), AtMost F.path r ∧ AtMost r F.path
/-- 入力と出力の条件（Lean、A4）：モデル M′ は、宣言した保存先のパスのファイルを読んだ関数 F の読み込みの呼び出しの戻り値のどれかと一致する。 -/
abbrev loadMaps (record : Record) (F : DeclaredSaveLoad) (M' : ObservedValue) : Prop :=
  ∃ r ∈ (record.callsWhere F.load fun c => ∃ r ∈ c.reads, AtMost r.location F.path ∧ AtMost F.path r.location).flatMap (·.returned), ObservedValueMatches M' r
/-- 入力と出力の条件（Lean、A4）：宣言したパスへのどの保存とどの読み込みでも、Lean に渡された、読み込んだファイルのチェックサムは、保存したファイルのチェックサムと一致する。 -/
abbrev savedFileLoaded (record : Record) (F : DeclaredSaveLoad) : Prop :=
  ∀ c ∈ record.callsOf F.save.name, ∀ w ∈ c.writes, AtMost w.location F.path ∧ AtMost F.path w.location →
    ∀ c' ∈ record.callsOf F.load, ∀ r ∈ c'.reads, AtMost r.location F.path ∧ AtMost F.path r.location → OptionMatches r.checksum w.checksum
/-- チェリーピックの条件（Lean、A4）：Lean に渡された、保存の呼び出しの時点の数は、保存の呼び出しの数と一致する。 -/
abbrev saveEpochCountMatches (record : Record) (F : DeclaredSaveLoad) : Prop :=
  AtMost (record.saveEpochs.filter fun p => decide (AtMost p.1 F.save.name ∧ AtMost F.save.name p.1)).length (record.callsOf F.save.name).length ∧ AtMost (record.callsOf F.save.name).length (record.saveEpochs.filter fun p => decide (AtMost p.1 F.save.name ∧ AtMost F.save.name p.1)).length
/-- チェリーピックの条件（Lean、A4）：どの保存の呼び出しでも、Lean に渡された時点は、宣言したエポック数と一致する。 -/
abbrev saveEpochMatches (record : Record) (F : DeclaredSaveLoad) : Prop :=
  ∀ p ∈ record.saveEpochs, AtMost p.1 F.save.name ∧ AtMost F.save.name p.1 → AtMost p.2 F.epoch ∧ AtMost F.epoch p.2
end SavesAndLoadsModel

/-! ### 定義 -/
/-- モデル M を、関数 F で保存し、読み込み、モデル M′ を得る。 -/
abbrev SavesAndLoadsModel (record : Record) (M : ObservedValue) (F : DeclaredSaveLoad) (M' : ObservedValue) : Prop :=
  CommitCondition record ∧ SavesAndLoadsModel.observed record ∧ SavesAndLoadsModel.recorded record
  ∧ ArgumentsRead record F.save.name ∧ DigestMatches record ∧ SavesAndLoadsModel.readByParser record ∧ SavesAndLoadsModel.passedToLean record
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
/-- artifact への記録条件（公理、A1）：実験のプロセスの推論（関数の名前、引数（設定値）、渡されたモデル、推論の後のモデル、推論のモード、渡されたデータ、返した予測値、渡されたシード、使われた乱数生成器の名前）の値は、OS レベルで観測される。 -/
abbrev observed (record : Record) : Prop := Observed .osLevel (record.calls, record.modelStates)
/-- artifact への記録条件（公理、A2）：実験のプロセスの推論（関数の名前、引数（設定値）、渡されたモデル、推論の後のモデル、推論のモード、渡されたデータ、返した予測値、渡されたシード、使われた乱数生成器の名前）の値は、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := RecordedIn record.artifact (record.calls, record.modelStates)
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop := Observed .parser (record.calls, record.modelStates)
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop := PassedToLean (record.calls, record.modelStates)
/-- コードの条件（Lean、A4）：関数 F のどの呼び出しでも、宣言した引数（設定値）のどれも、Lean に渡された引数（設定値）のどれかと一致する。 -/
abbrev functionMatches (record : Record) (F : DeclaredInference) : Prop := SettingsMatch record F.function
/-- 入力と出力の条件（Lean、A4）：どの i でも、予測値 Ŷᵢ は、モデル Mᵢ とデータ Dᵢ を受け取った関数 F の呼び出しの戻り値のどれかと一致する。 -/
abbrev callMaps (record : Record) (M : List ObservedValue) (D : List (List ObservedValue)) (F : DeclaredInference) (Yhat : List (List ObservedValue)) : Prop :=
  ForEachIndex₃ M D Yhat fun m d y => ∃ r ∈
    (record.callsWhere F.function.name fun c => (∃ i ∈ c.inputs, ObservedValueMatches m i) ∧ ∀ v ∈ d, (∃ i ∈ c.inputs, ObservedValueMatches v i)).map (·.returned), List.Forall₂ ObservedValueMatches y r
/-- リーク防止の条件（Lean、A4）：関数 F のどの呼び出しでも、Lean に渡された推論の入力のデータの項目のどれも、宣言した目的変数の項目のどれとも一致しない。 -/
abbrev noTargetsInInput (record : Record) (F : DeclaredInference) : Prop :=
  ∀ c ∈ record.callsOf F.function.name, ∀ d ∈ c.inputs, ∀ u ∈ d.fields, ∀ v ∈ F.targets, ¬ (AtMost u v ∧ AtMost v u)
/-- リーク防止の条件（Lean、A4）：Lean に渡された、推論の前後のモデルの記録の数は、関数 F の呼び出しの数と一致する。 -/
abbrev modelStateCountMatches (record : Record) (F : DeclaredInference) : Prop :=
  AtMost (record.modelStates.filter fun s => decide (AtMost s.function F.function.name ∧ AtMost F.function.name s.function)).length (record.callsOf F.function.name).length ∧ AtMost (record.callsOf F.function.name).length (record.modelStates.filter fun s => decide (AtMost s.function F.function.name ∧ AtMost F.function.name s.function)).length
/-- リーク防止の条件（Lean、A4）：関数 F のどの呼び出しでも、Lean に渡された推論の後のモデルは、Lean に渡された推論の前のモデルと一致する。 -/
abbrev modelUnchanged (record : Record) (F : DeclaredInference) : Prop :=
  ∀ s ∈ record.modelStates, AtMost s.function F.function.name ∧ AtMost F.function.name s.function → AtMost s.after s.before ∧ AtMost s.before s.after
/-- リーク防止の条件（Lean、A4）：関数 F のどの呼び出しでも、Lean に渡された推論のモード（学習モードか、評価モードか）は、宣言したモードと一致する。 -/
abbrev modeMatches (record : Record) (F : DeclaredInference) : Prop :=
  ∀ s ∈ record.modelStates, AtMost s.function F.function.name ∧ AtMost F.function.name s.function → AtMost s.mode F.mode ∧ AtMost F.mode s.mode
end Infers

/-! ### 定義 -/
/-- モデル M で、データ D を、関数 F で推論し、予測値 Ŷ を得る。 -/
abbrev Infers (record : Record) (M : List ObservedValue) (D : List (List ObservedValue)) (F : DeclaredInference) (Yhat : List (List ObservedValue)) : Prop :=
  CommitCondition record ∧ Infers.observed record ∧ Infers.recorded record
  ∧ ArgumentsRead record F.function.name ∧ DigestMatches record ∧ Infers.readByParser record ∧ Infers.passedToLean record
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
/-- artifact への記録条件（公理、A1）：実験の前にダウンロードした推論サーバーのアーカイブ（URL またはパス、ファイルのチェックサム）の値は、プロセスの外で観測される。 -/
abbrev archiveObserved (record : Record) : Prop := Observed .outsideProcess record.server.archive
/-- artifact への記録条件（公理、A2）：実験の前にダウンロードした推論サーバーのアーカイブ（URL またはパス、ファイルのチェックサム）の値は、artifact に記録される。 -/
abbrev archiveRecorded (record : Record) : Prop := RecordedIn record.artifact record.server.archive
/-- artifact への記録条件（公理、A1）：推論サーバーの実行（実行コマンド、引数）の値は、推論サーバーのプロセスの起動時の受け渡しで観測される。 -/
abbrev executionObserved (record : Record) : Prop := Observed .processStart record.server.command
/-- artifact への記録条件（公理、A2）：推論サーバーの実行（実行コマンド、引数）の値は、artifact に記録される。 -/
abbrev executionRecorded (record : Record) : Prop := RecordedIn record.artifact record.server.command
/-- artifact への記録条件（公理、A1）：推論サーバーの並列数（スレッド数、プロセス数、使う GPU の数）の値は、推論サーバーのプロセスの起動時の受け渡しで観測される。 -/
abbrev parallelismObserved (record : Record) : Prop := Observed .processStart record.server.parallelism
/-- artifact への記録条件（公理、A2）：推論サーバーの並列数（スレッド数、プロセス数、使う GPU の数）の値は、artifact に記録される。 -/
abbrev parallelismRecorded (record : Record) : Prop := RecordedIn record.artifact record.server.parallelism
/-- artifact への記録条件（公理、A1）：推論サーバーのプロセス（スレッド数、プロセス数、GPU を使うプロセスの数、メモリ使用量）の値は、実行中の読み取りで観測される。 -/
abbrev usageObserved (record : Record) : Prop := Observed .whileRunning record.server.sampledUsage
/-- artifact への記録条件（公理、A2）：推論サーバーのプロセス（スレッド数、プロセス数、GPU を使うプロセスの数、メモリ使用量）の値は、artifact に記録される。 -/
abbrev usageRecorded (record : Record) : Prop := RecordedIn record.artifact record.server.sampledUsage
/-- artifact への記録条件（公理、A1）：推論サーバーのプロセスの最大メモリ使用量の値は、終了時の受け取りで観測される。 -/
abbrev maxMemoryObserved (record : Record) : Prop := Observed .processEnd record.server.maxMemoryMebibytes
/-- artifact への記録条件（公理、A2）：推論サーバーのプロセスの最大メモリ使用量の値は、artifact に記録される。 -/
abbrev maxMemoryRecorded (record : Record) : Prop := RecordedIn record.artifact record.server.maxMemoryMebibytes
/-- artifact への記録条件（公理、A1）：推論サーバーが問い合わせまたは出力で答えた値（応答した場所、コンテキスト長、リクエストの同時処理数）は、起動の後にプロセスの外で観測される。 -/
abbrev answerObserved (record : Record) : Prop :=
  Observed .outsideProcess (record.server.address, record.server.contextLength, record.server.concurrentRequestCount)
/-- artifact への記録条件（公理、A2）：推論サーバーが問い合わせまたは出力で答えた値（応答した場所、コンテキスト長、リクエストの同時処理数）は、artifact に記録される。 -/
abbrev answerRecorded (record : Record) : Prop :=
  RecordedIn record.artifact (record.server.address, record.server.contextLength, record.server.concurrentRequestCount)
/-- artifact への記録条件（公理、A1）：推論サーバーが読み込んだと答えたパスのファイル（フォルダなら中のすべてのファイル）のチェックサムの値は、プロセスの外で観測される。 -/
abbrev loadedModelObserved (record : Record) : Prop := Observed .outsideProcess record.server.loadedModelChecksum
/-- artifact への記録条件（公理、A2）：推論サーバーが読み込んだと答えたパスのファイル（フォルダなら中のすべてのファイル）のチェックサムの値は、artifact に記録される。 -/
abbrev loadedModelRecorded (record : Record) : Prop := RecordedIn record.artifact record.server.loadedModelChecksum
/-- artifact への記録条件（公理、A1）：推論サーバーの出力のうち、宣言した形の行（リクエストの処理の行など）の値は、プロセスの外で観測される。 -/
abbrev logObserved (record : Record) : Prop :=
  Observed .outsideProcess (record.server.processedRequestCount, record.server.chatTemplateCheck)
/-- artifact への記録条件（公理、A2）：推論サーバーの出力のうち、宣言した形の行（リクエストの処理の行など）の値は、artifact に記録される。 -/
abbrev logRecorded (record : Record) : Prop :=
  RecordedIn record.artifact (record.server.processedRequestCount, record.server.chatTemplateCheck)
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop := Observed .parser (record.server, record.exchanges)
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop := PassedToLean (record.server, record.exchanges)
/-- 入力と出力の条件（Lean、A4）：Lean に渡された、推論サーバーが読み込んだモデルのファイルのチェックサムは、ファイル Z のチェックサムと一致する。 -/
abbrev loadedModelMatches (record : Record) (Z : ObservedFile) : Prop := AtMost record.server.loadedModelChecksum Z.checksum ∧ AtMost Z.checksum record.server.loadedModelChecksum
/-- 入力と出力の条件（Lean、A4）：Lean に渡された chat template の照合の結果（ひな形のチェックサム、思考の有無、合わなかったプロンプトの数）は、それぞれ宣言した chat template と思考の有無を当てたものと一致する場合の値（宣言したチェックサム、宣言した思考の有無、0）と一致する。 -/
abbrev chatTemplateApplied (record : Record) (H : DeclaredInferenceServer) : Prop :=
  AtMost record.server.chatTemplateCheck.templateChecksum H.chatTemplateChecksum ∧ AtMost H.chatTemplateChecksum record.server.chatTemplateCheck.templateChecksum ∧
    AtMost record.server.chatTemplateCheck.thinking H.thinking ∧ AtMost H.thinking record.server.chatTemplateCheck.thinking ∧ AtMost record.server.chatTemplateCheck.mismatchedPromptCount 0 ∧ AtMost 0 record.server.chatTemplateCheck.mismatchedPromptCount
/-- 入力と出力の条件（Lean、A4）：どのレスポンスでも、Lean に渡された、推論サーバーがコンテキスト長に達して生成を打ち切ったかどうかは、false と一致する。 -/
abbrev noTruncation (record : Record) : Prop := ∀ e ∈ record.exchanges, AtMost e.truncated false ∧ AtMost false e.truncated
/-- 入力と出力の条件（Lean、A4）：Lean に渡された、推論サーバーが処理したリクエストの数は、中継が記録したリクエストの数と一致する。 -/
abbrev processedCountMatches (record : Record) : Prop := AtMost record.server.processedRequestCount record.exchanges.length ∧ AtMost record.exchanges.length record.server.processedRequestCount
/-- 宣言一致の条件（Lean、A4）：Lean に渡された推論サーバーのアーカイブのチェックサムは、宣言したチェックサムと一致する。 -/
abbrev archiveMatches (record : Record) (H : DeclaredInferenceServer) : Prop := AtMost record.server.archive.checksum H.archiveChecksum ∧ AtMost H.archiveChecksum record.server.archive.checksum
/-- 宣言一致の条件（Lean、A4）：Lean に渡された推論サーバーの実行の値（実行コマンド、引数）は、宣言した実行の値と一致する。 -/
abbrev commandMatches (record : Record) (H : DeclaredInferenceServer) : Prop := AtMost record.server.command H.command ∧ AtMost H.command record.server.command
/-- 宣言一致の条件（Lean、A4）：Lean に渡された推論サーバーの並列数は、宣言した並列数と一致する。 -/
abbrev parallelismMatches (record : Record) (H : DeclaredInferenceServer) : Prop := ParallelismMatches record.server.parallelism H.parallelism
/-- 宣言一致の条件（Lean、A4）：Lean に渡された推論サーバーの実行中の値（スレッド数、プロセス数、GPU を使うプロセスの数）は、それぞれ Lean に渡された推論サーバーの並列数（スレッド数 × プロセス数、プロセス数、GPU の数）以下である。 -/
abbrev usageWithinParallelism (record : Record) : Prop :=
  AtMost record.server.sampledUsage.peakThreadCount (record.server.parallelism.threadCount * record.server.parallelism.processCount) ∧
    AtMost record.server.sampledUsage.peakProcessCount record.server.parallelism.processCount ∧
    AtMost record.server.sampledUsage.peakGpuProcessCount record.server.parallelism.gpuCount
/-- 宣言一致の条件（Lean、A4）：Lean に渡された推論サーバーの実行中のメモリ使用量は、Lean に渡された推論サーバーの最大メモリ使用量以下である。 -/
abbrev usageWithinMaxMemory (record : Record) : Prop :=
  AtMost record.server.sampledUsage.peakMemoryMebibytes record.server.maxMemoryMebibytes
/-- 宣言一致の条件（Lean、A4）：Lean に渡された推論サーバーの最大メモリ使用量は、宣言した上限以下である。 -/
abbrev maxMemoryWithinLimit (record : Record) (H : DeclaredInferenceServer) : Prop :=
  AtMost record.server.maxMemoryMebibytes H.memoryUsageLimitMebibytes
/-- 宣言一致の条件（Lean、A4）：Lean に渡された推論サーバーのコンテキスト長は、宣言したコンテキスト長と一致する。 -/
abbrev contextLengthMatches (record : Record) (H : DeclaredInferenceServer) : Prop := AtMost record.server.contextLength H.contextLength ∧ AtMost H.contextLength record.server.contextLength
/-- 宣言一致の条件（Lean、A4）：Lean に渡された推論サーバーのリクエストの同時処理数は、宣言した同時処理数と一致する。 -/
abbrev concurrencyMatches (record : Record) (H : DeclaredInferenceServer) : Prop :=
  AtMost record.server.concurrentRequestCount H.concurrentRequestCount ∧ AtMost H.concurrentRequestCount record.server.concurrentRequestCount
/-- 宣言一致の条件（Lean、A4）：どのリクエストでも、Lean に渡された、推論サーバーがキャッシュから使い回したトークンの数は、0 と一致する。 -/
abbrev noCachedTokens (record : Record) : Prop := ∀ e ∈ record.exchanges, AtMost e.cachedTokenCount 0 ∧ AtMost 0 e.cachedTokenCount
end RunsInferenceServer

/-! ### 定義 -/
/-- 推論サーバー H で、ファイル Z のモデルを動かす。 -/
abbrev RunsInferenceServer (record : Record) (H : DeclaredInferenceServer) (Z : ObservedFile) : Prop :=
  CommitCondition record
  ∧ RunsInferenceServer.archiveObserved record ∧ RunsInferenceServer.archiveRecorded record ∧ RunsInferenceServer.executionObserved record ∧ RunsInferenceServer.executionRecorded record
  ∧ RunsInferenceServer.parallelismObserved record ∧ RunsInferenceServer.parallelismRecorded record ∧ RunsInferenceServer.usageObserved record ∧ RunsInferenceServer.usageRecorded record
  ∧ RunsInferenceServer.maxMemoryObserved record ∧ RunsInferenceServer.maxMemoryRecorded record ∧ RunsInferenceServer.answerObserved record ∧ RunsInferenceServer.answerRecorded record
  ∧ RunsInferenceServer.loadedModelObserved record ∧ RunsInferenceServer.loadedModelRecorded record ∧ RunsInferenceServer.logObserved record ∧ RunsInferenceServer.logRecorded record
  ∧ DigestMatches record ∧ RunsInferenceServer.readByParser record ∧ RunsInferenceServer.passedToLean record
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
/-- artifact への記録条件（公理、A1）：実験のプロセスのプロンプトの作成（読み書きした関数、読み書きしたファイル、呼び出しのプロセスと順番、プロセスの親子と起動・終了の順番）の値は、OS レベルで観測される。 -/
abbrev observed (record : Record) : Prop := Observed .osLevel (record.calls, record.processes, record.folderOperations)
/-- artifact への記録条件（公理、A2）：実験のプロセスのプロンプトの作成（読み書きした関数、読み書きしたファイル、呼び出しのプロセスと順番、プロセスの親子と起動・終了の順番）の値は、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := RecordedIn record.artifact (record.calls, record.processes, record.folderOperations)
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop := Observed .parser (record.calls, record.processes, record.folderOperations)
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop := PassedToLean (record.calls, record.processes, record.folderOperations)
/-- コードの条件（Lean、A4）：Lean に渡されたプロンプトの書き込みの関数の並びは、宣言した関数の並びと一致する。 -/
abbrev promptWritersMatch (record : Record) (F : DeclaredPromptCreation) : Prop := FolderUse.functionsMatch record "write" F.promptWrites
/-- コードの条件（Lean、A4）：（数を宣言した場合）どの関数でも、Lean に渡されたプロンプトの書き込みのファイルの数は、宣言した数と一致する。 -/
abbrev promptWriteCountsMatch (record : Record) (F : DeclaredPromptCreation) : Prop := FolderUse.countsMatch record "write" F.promptWrites
/-- コードの条件（Lean、A4）：（上限を宣言した場合）どの関数でも、Lean に渡されたプロンプトの書き込みのファイルの数は、宣言した上限以下である。 -/
abbrev promptWriteCountsWithinLimit (record : Record) (F : DeclaredPromptCreation) : Prop :=
  FolderUse.countsWithinLimit record "write" F.promptWrites
/-- 入力と出力の条件（Lean、A4）：どの i でも、プロンプト Pᵢ は、データ Dᵢ を読んだ関数 F の呼び出しが書き込んだプロンプトのどれかと一致する。 -/
abbrev callsMap (record : Record) (D : List (List ObservedValue)) (F : DeclaredPromptCreation) (P : List ObservedValue) : Prop :=
  ForEachIndex D P fun d p => ∃ r ∈
    (record.callsWhere F.function.name fun c => ∀ v ∈ d, (∃ i ∈ c.inputs, ObservedValueMatches v i)).flatMap (·.writes), ObservedValueMatches p r
/-- 入力と出力の条件（Lean、A4）：どの i でも、プロンプト Pᵢ を書いた関数 F のどれかの呼び出しで、データ Wᵢ のどれも、Lean に渡された、渡されたもののどれかと一致する。 -/
abbrev requiredDataPassed (record : Record) (W : List (List ObservedValue)) (F : DeclaredPromptCreation) (P : List ObservedValue) : Prop :=
  ForEachIndex W P fun w p => ∃ c ∈ record.callsWhere F.function.name (fun c => (∃ w' ∈ c.writes, ObservedValueMatches p w')), ∀ u ∈ w, ∃ v ∈ c.inputs, ObservedValueMatches u v
/-- 入力と出力の条件（Lean、A4）：どの i でも、プロンプト Pᵢ を書いた関数 F のどの呼び出しでも、Lean に渡された、渡されたもののうち W に入るもののどれも、Wᵢ のどれかと一致する。 -/
abbrev onlyOwnRequiredData (record : Record) (W : List (List ObservedValue)) (F : DeclaredPromptCreation) (P : List ObservedValue) : Prop :=
  ForEachIndex W P fun w p => ∀ c ∈ record.callsWhere F.function.name (fun c => (∃ w' ∈ c.writes, ObservedValueMatches p w')),
    ∀ u ∈ (c.inputs.filter fun x => decide (∃ y ∈ W.flatten, ObservedValueMatches x y)), ∃ v ∈ w, ObservedValueMatches u v
/-- 入力と出力の条件（Lean、A4）：（ひな形を使う場合）Lean に渡された、ひな形の照合の結果（データとプロンプトの組、合わなかった組）は、宣言したプロンプトのひな形に、どの i でもデータ Dᵢ を埋め込んだものがプロンプト Pᵢ である場合の値（D と P の組、空）と一致する。 -/
abbrev templateApplied (record : Record) (D : List (List ObservedValue)) (F : DeclaredPromptCreation) (P : List ObservedValue) : Prop :=
  ∀ t ∈ F.template.toList,
    List.Forall₂ (fun a b => PromptPairsMatch a.1 b.1 ∧ PromptPairsMatch a.2 b.2)
      ((record.promptTemplateChecks.filter fun k => decide (AtMost k.template t.template ∧ AtMost t.template k.template ∧ AtMost k.placeholder t.placeholder ∧ AtMost t.placeholder k.placeholder)).map fun k => (k.pairs, k.mismatched))
      [(D.zip P, [])]
end CreatesPrompts

/-! ### 定義 -/
/-- データ D から、関数 F で、プロンプト P を作る（どの i でも、データ Wᵢ はプロンプト Pᵢ を書く呼び出しに渡す）。 -/
abbrev CreatesPrompts (record : Record) (D : List (List ObservedValue)) (W : List (List ObservedValue)) (F : DeclaredPromptCreation) (P : List ObservedValue) : Prop :=
  CommitCondition record ∧ CreatesPrompts.observed record ∧ CreatesPrompts.recorded record
  ∧ ArgumentsRead record F.function.name ∧ DigestMatches record ∧ CreatesPrompts.readByParser record ∧ CreatesPrompts.passedToLean record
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
/-- artifact への記録条件（公理、A1）：実験のプロセスの LLM の呼び出し（読み書きした関数、読み書きしたファイル、接続先、呼び出しのプロセスと順番、プロセスの親子と起動・終了の順番）の値は、OS レベルで観測される。 -/
abbrev observed (record : Record) : Prop :=
  Observed .osLevel (record.calls, record.processes, record.folderOperations, record.connections)
/-- artifact への記録条件（公理、A2）：実験のプロセスの LLM の呼び出し（読み書きした関数、読み書きしたファイル、接続先、呼び出しのプロセスと順番、プロセスの親子と起動・終了の順番）の値は、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop :=
  RecordedIn record.artifact (record.calls, record.processes, record.folderOperations, record.connections)
/-- artifact への記録条件（公理、A1）：実験のプロセスの通信（送り先、リクエスト、レスポンス）の値は、プロセスの外の中継で観測される。 -/
abbrev exchangesObserved (record : Record) : Prop := Observed .relay record.exchanges
/-- artifact への記録条件（公理、A2）：実験のプロセスの通信（送り先、リクエスト、レスポンス）の値は、artifact に記録される。 -/
abbrev exchangesRecorded (record : Record) : Prop := RecordedIn record.artifact record.exchanges
/-- artifact への記録条件（Lean、A4）：Lean に渡された実験のプロセスの接続先は、宣言した接続先（中継）と一致する。 -/
abbrev connectionsOnlyRelay (record : Record) (F : DeclaredLlmCall) : Prop := List.Forall₂ (fun a b => AtMost a b ∧ AtMost b a) record.connections F.connections
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop :=
  Observed .parser (record.calls, record.processes, record.folderOperations, record.connections, record.exchanges)
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop :=
  PassedToLean (record.calls, record.processes, record.folderOperations, record.connections, record.exchanges)
/-- コードの条件（Lean、A4）：Lean に渡されたレスポンスの書き込みの関数の並びは、宣言した関数の並びと一致する。 -/
abbrev responseWritersMatch (record : Record) (F : DeclaredLlmCall) : Prop := FolderUse.functionsMatch record "write" F.responseWrites
/-- コードの条件（Lean、A4）：（数を宣言した場合）どの関数でも、Lean に渡されたレスポンスの書き込みのファイルの数は、宣言した数と一致する。 -/
abbrev responseWriteCountsMatch (record : Record) (F : DeclaredLlmCall) : Prop := FolderUse.countsMatch record "write" F.responseWrites
/-- コードの条件（Lean、A4）：（上限を宣言した場合）どの関数でも、Lean に渡されたレスポンスの書き込みのファイルの数は、宣言した上限以下である。 -/
abbrev responseWriteCountsWithinLimit (record : Record) (F : DeclaredLlmCall) : Prop :=
  FolderUse.countsWithinLimit record "write" F.responseWrites
/-- コードの条件（Lean、A4）：どのリクエストでも、Lean に渡されたリクエストの送り先と設定（モデルの名前、出力の上限）は、宣言した送り先と設定と一致する。 -/
abbrev requestsMatch (record : Record) (F : DeclaredLlmCall) (θ : DeclaredLlmSettings) : Prop :=
  ∀ e ∈ record.exchangesOf F.function.name, AtMost e.upstream F.endpoint ∧ AtMost F.endpoint e.upstream ∧ List.Forall₂ (fun a b => AtMost a b ∧ AtMost b a) e.settings θ.request
/-- コードの条件（Lean、A4）：Lean に渡されたプロンプトの読み込みの関数の並びは、宣言した関数の並びと一致する。 -/
abbrev promptReadersMatch (record : Record) (F : DeclaredLlmCall) : Prop := FolderUse.functionsMatch record "read" F.promptReads
/-- コードの条件（Lean、A4）：（数を宣言した場合）どの関数でも、Lean に渡されたプロンプトの読み込みのファイルの数は、宣言した数と一致する。 -/
abbrev promptReadCountsMatch (record : Record) (F : DeclaredLlmCall) : Prop := FolderUse.countsMatch record "read" F.promptReads
/-- コードの条件（Lean、A4）：（上限を宣言した場合）どの関数でも、Lean に渡されたプロンプトの読み込みのファイルの数は、宣言した上限以下である。 -/
abbrev promptReadCountsWithinLimit (record : Record) (F : DeclaredLlmCall) : Prop := FolderUse.countsWithinLimit record "read" F.promptReads
/-- 入力と出力の条件（Lean、A4）：どの値でも、Lean に渡された、関数 F のリクエストのプロンプトのうちその値と一致するものの数は、プロンプト P のうちその値と一致するものの数と一致する。 -/
abbrev requestPromptsMatch (record : Record) (P : List ObservedValue) (F : DeclaredLlmCall) : Prop :=
  ∀ u ∈ (record.exchangesOf F.function.name).map (fun e => some e.prompt) ++ P.map (·.checksum),
    AtMost (((record.exchangesOf F.function.name).map (fun e => some e.prompt)).countP fun v => decide (OptionMatches u v)) ((P.map (·.checksum)).countP fun v => decide (OptionMatches u v)) ∧ AtMost ((P.map (·.checksum)).countP fun v => decide (OptionMatches u v)) (((record.exchangesOf F.function.name).map (fun e => some e.prompt)).countP fun v => decide (OptionMatches u v))
/-- 入力と出力の条件（Lean、A4）：どの値でも、Lean に渡された、関数 F が書き込んだレスポンスのうちその値と一致するものの数は、中継が記録したレスポンスのうちその値と一致するものの数と一致する。 -/
abbrev writtenResponsesMatchRelay (record : Record) (F : DeclaredLlmCall) : Prop :=
  ∀ u ∈ ((record.callsOf F.function.name).flatMap (·.writes)).map (·.checksum) ++ (record.exchangesOf F.function.name).map (fun e => some e.response),
    AtMost ((((record.callsOf F.function.name).flatMap (·.writes)).map (·.checksum)).countP fun v => decide (OptionMatches u v)) (((record.exchangesOf F.function.name).map (fun e => some e.response)).countP fun v => decide (OptionMatches u v)) ∧ AtMost (((record.exchangesOf F.function.name).map (fun e => some e.response)).countP fun v => decide (OptionMatches u v)) ((((record.callsOf F.function.name).flatMap (·.writes)).map (·.checksum)).countP fun v => decide (OptionMatches u v))
/-- 入力と出力の条件（Lean、A4）：どの i でも、レスポンス Aᵢ は、プロンプト Pᵢ を読んだ関数 F の呼び出しが書き込んだレスポンスのどれかと一致する。 -/
abbrev callsMap (record : Record) (P : List ObservedValue) (F : DeclaredLlmCall) (A : List ObservedValue) : Prop :=
  ForEachIndex P A fun p a => ∃ r ∈
    (record.callsWhere F.function.name fun c => (∃ i ∈ c.inputs, ObservedValueMatches p i)).flatMap (·.writes), ObservedValueMatches a r
/-- 宣言一致の条件（Lean、A4）：成功したどのレスポンスでも、Lean に渡されたレスポンスのモデルの名前は、宣言したモデルの名前と一致する。 -/
abbrev modelMatches (record : Record) (F : DeclaredLlmCall) (M : String) : Prop :=
  ∀ e ∈ record.exchangesOf F.function.name, AtMost e.status 200 ∧ AtMost 200 e.status → AtMost e.model M ∧ AtMost M e.model
/-- 宣言一致の条件（Lean、A4）：成功したどのレスポンスでも、Lean に渡された推論サーバーの応答のサンプリングの設定値（温度、top-k、top-p、min-p、繰り返しのペナルティ、サンプラーの並び）は、宣言した設定値と一致する。 -/
abbrev samplingMatches (record : Record) (F : DeclaredLlmCall) (θ : DeclaredLlmSettings) : Prop :=
  ∀ e ∈ record.exchangesOf F.function.name, AtMost e.status 200 ∧ AtMost 200 e.status → AtMost e.sampling θ.sampling ∧ AtMost θ.sampling e.sampling
/-- 宣言一致の条件（Lean、A4）：Lean に渡された、検証機構が起動した推論サーバーの場所の長さは、1 以上である。 -/
abbrev serverStarted (record : Record) : Prop := AtMost 1 record.server.address.length
/-- 宣言一致の条件（Lean、A4）：どのリクエストでも、Lean に渡された、送り先が検証機構が起動した推論サーバーの場所から始まるかどうかは、true と一致する。 -/
abbrev sentToStartedServer (record : Record) (F : DeclaredLlmCall) : Prop :=
  ∀ e ∈ record.exchangesOf F.function.name, AtMost (e.upstream.startsWith (record.server.address ++ "/")) true ∧ AtMost true (e.upstream.startsWith (record.server.address ++ "/"))
/-- リーク防止の条件（Lean、A4）：どのリクエストでも、Lean に渡された、プロンプトにある正解のデータ（正解だけにある行）の行の数は、0 と一致する。 -/
abbrev noAnswerInPrompts (record : Record) (F : DeclaredLlmCall) : Prop :=
  ∀ e ∈ record.exchangesOf F.function.name, AtMost e.answerLineCount 0 ∧ AtMost 0 e.answerLineCount
/-- チェリーピックの条件（Lean、A4）：（数を宣言した場合）Lean に渡された呼び出しの数は、失敗した呼び出しも含めて、宣言した数と一致する。 -/
abbrev requestCountMatches (record : Record) (F : DeclaredLlmCall) : Prop :=
  ∀ n ∈ F.requestCount.exactly?.toList, AtMost (record.exchangesOf F.function.name).length n ∧ AtMost n (record.exchangesOf F.function.name).length
/-- チェリーピックの条件（Lean、A4）：（上限を宣言した場合）Lean に渡された呼び出しの数は、失敗した呼び出しも含めて、宣言した上限以下である。 -/
abbrev requestCountWithinLimit (record : Record) (F : DeclaredLlmCall) : Prop :=
  ∀ n ∈ F.requestCount.atMost?.toList, AtMost (record.exchangesOf F.function.name).length n
/-- 乱数の条件（Lean、A4）：成功したどのレスポンスでも、Lean に渡されたシードは、宣言したシードと一致する。 -/
abbrev seedMatches (record : Record) (F : DeclaredLlmCall) (θ : DeclaredLlmSettings) : Prop :=
  ∀ e ∈ record.exchangesOf F.function.name, AtMost e.status 200 ∧ AtMost 200 e.status → OptionMatches e.seed θ.seed
/-- 乱数の条件（Lean、A4）：成功したどのレスポンスでも、Lean に渡された、推論サーバーが返した版は、宣言した版と一致する。 -/
abbrev serverVersionMatches (record : Record) (F : DeclaredLlmCall) (θ : DeclaredLlmSettings) : Prop :=
  ∀ e ∈ record.exchangesOf F.function.name, AtMost e.status 200 ∧ AtMost 200 e.status → OptionMatches e.serverVersion θ.serverVersion
end CallsLlm

/-! ### 定義 -/
/-- プロンプト P を、関数 F で、LLM（モデル M、設定値 θ）に送り、レスポンス A を受け取る。 -/
abbrev CallsLlm (record : Record) (P : List ObservedValue) (F : DeclaredLlmCall) (M : String) (θ : DeclaredLlmSettings) (A : List ObservedValue) : Prop :=
  CommitCondition record ∧ CallsLlm.observed record ∧ CallsLlm.recorded record ∧ CallsLlm.exchangesObserved record ∧ CallsLlm.exchangesRecorded record ∧ CallsLlm.connectionsOnlyRelay record F
  ∧ ArgumentsRead record F.function.name ∧ DigestMatches record ∧ CallsLlm.readByParser record ∧ CallsLlm.passedToLean record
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
/-- artifact への記録条件（公理、A1）：実験のプロセスの取り出し（関数の名前、引数、読み書きした関数、読み書きしたファイル、呼び出しのプロセスと順番、プロセスの親子と起動・終了の順番）の値は、OS レベルで観測される。 -/
abbrev observed (record : Record) : Prop := Observed .osLevel (record.calls, record.processes, record.folderOperations)
/-- artifact への記録条件（公理、A2）：実験のプロセスの取り出し（関数の名前、引数、読み書きした関数、読み書きしたファイル、呼び出しのプロセスと順番、プロセスの親子と起動・終了の順番）の値は、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := RecordedIn record.artifact (record.calls, record.processes, record.folderOperations)
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop := Observed .parser (record.calls, record.processes, record.folderOperations)
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop := PassedToLean (record.calls, record.processes, record.folderOperations)
/-- コードの条件（Lean、A4）：Lean に渡された出力の書き込みの関数の並びは、宣言した関数の並びと一致する。 -/
abbrev outputWritersMatch (record : Record) (F : DeclaredExtract) : Prop := FolderUse.functionsMatch record "write" F.outputWrites
/-- コードの条件（Lean、A4）：（数を宣言した場合）どの関数でも、Lean に渡された出力の書き込みのファイルの数は、宣言した数と一致する。 -/
abbrev outputWriteCountsMatch (record : Record) (F : DeclaredExtract) : Prop := FolderUse.countsMatch record "write" F.outputWrites
/-- コードの条件（Lean、A4）：（上限を宣言した場合）どの関数でも、Lean に渡された出力の書き込みのファイルの数は、宣言した上限以下である。 -/
abbrev outputWriteCountsWithinLimit (record : Record) (F : DeclaredExtract) : Prop := FolderUse.countsWithinLimit record "write" F.outputWrites
/-- コードの条件（Lean、A4）：Lean に渡されたレスポンスの読み込みの関数の並びは、宣言した関数の並びと一致する。 -/
abbrev responseReadersMatch (record : Record) (F : DeclaredExtract) : Prop := FolderUse.functionsMatch record "read" F.responseReads
/-- コードの条件（Lean、A4）：（数を宣言した場合）どの関数でも、Lean に渡されたレスポンスの読み込みのファイルの数は、宣言した数と一致する。 -/
abbrev responseReadCountsMatch (record : Record) (F : DeclaredExtract) : Prop := FolderUse.countsMatch record "read" F.responseReads
/-- コードの条件（Lean、A4）：（上限を宣言した場合）どの関数でも、Lean に渡されたレスポンスの読み込みのファイルの数は、宣言した上限以下である。 -/
abbrev responseReadCountsWithinLimit (record : Record) (F : DeclaredExtract) : Prop :=
  FolderUse.countsWithinLimit record "read" F.responseReads
/-- 入力と出力の条件（Lean、A4）：どの i でも、出力 Oᵢ は、レスポンス Aᵢ を読んだ関数 F の呼び出しが書き込んだ出力のどれかと一致する。 -/
abbrev callsMap (record : Record) (A : List ObservedValue) (F : DeclaredExtract) (O : List ObservedValue) : Prop :=
  ForEachIndex A O fun a o => ∃ r ∈
    (record.callsWhere F.function.name fun c => (∃ i ∈ c.inputs, ObservedValueMatches a i)).flatMap (·.writes), ObservedValueMatches o r
/-- 入力と出力の条件（Lean、A4）：Lean に渡された、関数 F の取り出しの出力は、出力 O と一致する。 -/
abbrev outputsMatch (record : Record) (F : DeclaredExtract) (O : List ObservedValue) : Prop :=
  List.Forall₂ (List.Forall₂ ObservedValueMatches) ((record.extractionChecks.filter (fun k => decide (AtMost k.function F.function.name ∧ AtMost F.function.name k.function))).map (·.outputs)) [O]
/-- 入力と出力の条件（Lean、A4）：出力 O のどの値も、Lean に渡された、関数 F に渡されたものの文だけから成る出力（空の出力を含む）のどれかと一致する。 -/
abbrev fromInputs (record : Record) (F : DeclaredExtract) (O : List ObservedValue) : Prop :=
  ∀ k ∈ record.extractionChecks.filter (fun k => decide (AtMost k.function F.function.name ∧ AtMost F.function.name k.function)),
    ∀ u ∈ O, ∃ v ∈ O.filter (·.isEmpty) ++ k.fromInputs, ObservedValueMatches u v
/-- チェリーピックの条件（Lean、A4）：（数を宣言した場合）Lean に渡された取り出しの出力の数は、取り出せなかったものも含めて、宣言した数と一致する。 -/
abbrev outputCountMatches (F : DeclaredExtract) (O : List ObservedValue) : Prop := ∀ n ∈ F.outputCount.exactly?.toList, AtMost O.length n ∧ AtMost n O.length
/-- チェリーピックの条件（Lean、A4）：（上限を宣言した場合）Lean に渡された取り出しの出力の数は、取り出せなかったものも含めて、宣言した上限以下である。 -/
abbrev outputCountWithinLimit (F : DeclaredExtract) (O : List ObservedValue) : Prop := ∀ n ∈ F.outputCount.atMost?.toList, AtMost O.length n
end ExtractsOutputs

/-! ### 定義 -/
/-- LLM のレスポンス A から、関数 F で、出力 O を取り出す。 -/
abbrev ExtractsOutputs (record : Record) (A : List ObservedValue) (F : DeclaredExtract) (O : List ObservedValue) : Prop :=
  CommitCondition record ∧ ExtractsOutputs.observed record ∧ ExtractsOutputs.recorded record
  ∧ ArgumentsRead record F.function.name ∧ DigestMatches record ∧ ExtractsOutputs.readByParser record ∧ ExtractsOutputs.passedToLean record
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
/-- artifact への記録条件（公理、A1）：実験のプロセスの後処理（関数の名前、引数、渡された出力、渡されたデータ、返した出力、渡されたシード、使われた乱数生成器の名前、呼び出しのプロセスと順番、プロセスの親子と起動・終了の順番）の値は、OS レベルで観測される。 -/
abbrev observed (record : Record) : Prop := Observed .osLevel (record.calls, record.processes)
/-- artifact への記録条件（公理、A2）：実験のプロセスの後処理（関数の名前、引数、渡された出力、渡されたデータ、返した出力、渡されたシード、使われた乱数生成器の名前、呼び出しのプロセスと順番、プロセスの親子と起動・終了の順番）の値は、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := RecordedIn record.artifact (record.calls, record.processes)
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop := Observed .parser (record.calls, record.processes)
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop := PassedToLean (record.calls, record.processes)
/-- コードの条件（Lean、A4）：（数を宣言した場合）Lean に渡された後処理の呼び出しの数は、宣言した数と一致する。 -/
abbrev callCountMatches (record : Record) (F : DeclaredPostprocess) : Prop :=
  ∀ n ∈ F.callCount.exactly?.toList, AtMost (record.callsOf F.function.name).length n ∧ AtMost n (record.callsOf F.function.name).length
/-- コードの条件（Lean、A4）：（上限を宣言した場合）Lean に渡された後処理の呼び出しの数は、宣言した上限以下である。 -/
abbrev callCountWithinLimit (record : Record) (F : DeclaredPostprocess) : Prop :=
  ∀ n ∈ F.callCount.atMost?.toList, AtMost (record.callsOf F.function.name).length n
/-- コードの条件（Lean、A4）：関数 F のどの呼び出しでも、宣言した引数のどれも、Lean に渡された引数のどれかと一致する。 -/
abbrev functionMatches (record : Record) (F : DeclaredPostprocess) : Prop := SettingsMatch record F.function
/-- 入力と出力の条件（Lean、A4）：どの i でも、出力 Oᵢ は、出力 Ŷᵢ とデータ Dᵢ を受け取った関数 F の呼び出しの戻り値のどれかと一致する。 -/
abbrev callMaps (record : Record) (Yhat D : List (List ObservedValue)) (F : DeclaredPostprocess) (O : List (List ObservedValue)) : Prop :=
  ForEachIndex₃ Yhat D O fun y d o => ∃ r ∈
    (record.callsWhere F.function.name fun c => (∀ v ∈ y, (∃ i ∈ c.inputs, ObservedValueMatches v i)) ∧ ∀ v ∈ d, (∃ i ∈ c.inputs, ObservedValueMatches v i)).map (·.returned), List.Forall₂ ObservedValueMatches o r
/-- リーク防止の条件（Lean、A4）：関数 F のどの呼び出しでも、どれか 1 つの出力 Ŷᵢ とデータ Dᵢ で、Lean に渡された、渡されたもののどれも、Ŷᵢ と Dᵢ を合わせたもののどれかと一致する。 -/
abbrev onlyOutputs (record : Record) (Yhat D : List (List ObservedValue)) (F : DeclaredPostprocess) : Prop :=
  ∀ c ∈ record.callsOf F.function.name, ∃ p ∈ Yhat.zip D, ∀ u ∈ c.inputs, ∃ v ∈ p.1 ++ p.2, ObservedValueMatches u v
end Postprocesses

/-! ### 定義 -/
/-- 出力 Ŷ（推論の予測値や、LLM から取り出した出力）を、データ D を使い、関数 F で後処理し、出力 O を得る（データを使わない後処理では、Dᵢ は空）。 -/
abbrev Postprocesses (record : Record) (Yhat D : List (List ObservedValue)) (F : DeclaredPostprocess) (O : List (List ObservedValue)) : Prop :=
  CommitCondition record ∧ Postprocesses.observed record ∧ Postprocesses.recorded record
  ∧ ArgumentsRead record F.function.name ∧ DigestMatches record ∧ Postprocesses.readByParser record ∧ Postprocesses.passedToLean record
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
/-- artifact への記録条件（公理、A1）：実験のプロセスの評価指標（関数の名前、引数（設定値）、渡された予測値、渡された目的変数、返した値、読み書きした関数、読み書きしたファイル）の値は、OS レベルで観測される。 -/
abbrev observed (record : Record) : Prop := Observed .osLevel (record.calls, record.fileWriters)
/-- artifact への記録条件（公理、A2）：実験のプロセスの評価指標（関数の名前、引数（設定値）、渡された予測値、渡された目的変数、返した値、読み書きした関数、読み書きしたファイル）の値は、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := RecordedIn record.artifact (record.calls, record.fileWriters)
/-- artifact への記録条件（GitHub、A4）：artifact の宣言した出力の名前の値の並びは、評価指標の関数が返した値 V の並びと一致する。 -/
abbrev valuesOutput (record : Record) (F : DeclaredEvaluate) (V : List ObservedValue) : Prop :=
  AtMost (valuesAt record.outputs F.output) [V.filterMap (·.number)] ∧ AtMost [V.filterMap (·.number)] (valuesAt record.outputs F.output)
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop :=
  Observed .parser (record.calls, record.fileWriters, record.outputs, record.outputFlags)
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop :=
  PassedToLean (record.calls, record.fileWriters, record.outputs, record.outputFlags)
/-- コードの条件（Lean、A4）：関数 F のどの呼び出しでも、宣言した引数（設定値）のどれも、Lean に渡された引数（設定値）のどれかと一致する。 -/
abbrev functionMatches (record : Record) (F : DeclaredEvaluate) : Prop := SettingsMatch record F.function
/-- 入力と出力の条件（Lean、A4）：どの i でも、値 Vᵢ は、予測値 Ŷᵢ と正解 Yᵢ を受け取った関数 F の呼び出しの戻り値のどれかと一致する。 -/
abbrev callsMap (record : Record) (Yhat Y : List ObservedValue) (F : DeclaredEvaluate) (V : List ObservedValue) : Prop :=
  ForEachIndex₃ Yhat Y V fun y a v => ∃ r ∈
    (record.callsWhere F.function.name fun c => (∃ i ∈ c.inputs, ObservedValueMatches y i) ∧ (∃ i ∈ c.inputs, ObservedValueMatches a i)).flatMap (·.returned), ObservedValueMatches v r
/-- 入力と出力の条件（Lean、A4）：どの i でも、正解 Yᵢ は、予測値 Ŷᵢ を受け取った関数 F の呼び出しの入力のどれかと一致する。 -/
abbrev rowsAligned (record : Record) (Yhat Y : List ObservedValue) (F : DeclaredEvaluate) : Prop :=
  ForEachIndex Yhat Y fun y a => ∃ r ∈
    (record.callsWhere F.function.name fun c => (∃ i ∈ c.inputs, ObservedValueMatches y i)).flatMap (·.inputs), ObservedValueMatches a r
/-- チェリーピックの条件（Lean、A4）：Lean に渡された artifact の失敗の印の数は、値 V の数と一致する。 -/
abbrev flagCountMatches (record : Record) (F : DeclaredEvaluate) (V : List ObservedValue) : Prop :=
  AtMost ((valuesAt record.outputFlags F.flagOutput).map List.length) [V.length] ∧ AtMost [V.length] ((valuesAt record.outputFlags F.flagOutput).map List.length)
/-- チェリーピックの条件（Lean、A4）：評価指標を計算できなかったどの出力でも、値 Vᵢ は、宣言した値と一致する。 -/
abbrev failedValueMatches (record : Record) (F : DeclaredEvaluate) (V : List ObservedValue) : Prop :=
  ∀ flags ∈ valuesAt record.outputFlags F.flagOutput, ∀ p ∈ V.zip flags, AtMost p.2 false ∧ AtMost false p.2 → OptionMatches p.1.number (some F.failedValue)
/-- チェリーピックの条件（Lean、A4）：予測値 Ŷ のうち、空のものの数は、Lean に渡された、評価指標を計算できなかった出力の数以下である。 -/
abbrev emptyPredictionsFailed (record : Record) (Yhat : List ObservedValue) (F : DeclaredEvaluate) : Prop :=
  ∀ flags ∈ valuesAt record.outputFlags F.flagOutput, AtMost (Yhat.countP ObservedValue.isEmpty) (flags.countP fun b => decide (AtMost b false ∧ AtMost false b))
/-- artifact への記録条件（Lean、A4）：Lean に渡された実験の出力の書き込みの関数は、宣言した関数と一致する。 -/
abbrev outputWritersMatch (record : Record) (F : DeclaredEvaluate) : Prop :=
  AtMost (valuesAt record.fileWriters F.outputFile) [F.outputWriters] ∧ AtMost [F.outputWriters] (valuesAt record.fileWriters F.outputFile)
end ComputesMetric

/-! ### 定義 -/
/-- 予測値 Ŷ と正解 Y から、関数 F で評価指標を計算し、値 V を得る。 -/
abbrev ComputesMetric (record : Record) (Yhat Y : List ObservedValue) (F : DeclaredEvaluate) (V : List ObservedValue) : Prop :=
  CommitCondition record ∧ ComputesMetric.observed record ∧ ComputesMetric.recorded record ∧ ComputesMetric.valuesOutput record F V
  ∧ ArgumentsRead record F.function.name ∧ DigestMatches record ∧ ComputesMetric.readByParser record ∧ ComputesMetric.passedToLean record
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
/-- artifact への記録条件（公理、A1）：実験のプロセスの集計（関数の名前、引数（設定値）、渡された値、返した値、読み書きした関数、読み書きしたファイル）の値は、OS レベルで観測される。 -/
abbrev observed (record : Record) : Prop := Observed .osLevel (record.calls, record.fileWriters)
/-- artifact への記録条件（公理、A2）：実験のプロセスの集計（関数の名前、引数（設定値）、渡された値、返した値、読み書きした関数、読み書きしたファイル）の値は、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := RecordedIn record.artifact (record.calls, record.fileWriters)
/-- artifact への記録条件（GitHub、A4）：artifact の宣言した出力の名前の値は、集計の関数が返した値 G₁, …, Gₙ の並びと一致する。 -/
abbrev valueOutput (record : Record) (F : DeclaredAggregate) (G : List ObservedValue) : Prop :=
  AtMost (valuesAt record.outputs F.output) [G.filterMap (·.number)] ∧ AtMost [G.filterMap (·.number)] (valuesAt record.outputs F.output)
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop := Observed .parser (record.calls, record.fileWriters, record.outputs)
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop := PassedToLean (record.calls, record.fileWriters, record.outputs)
/-- コードの条件（Lean、A4）：関数 F のどの呼び出しでも、宣言した引数（設定値）のどれも、Lean に渡された引数（設定値）のどれかと一致する。 -/
abbrev functionMatches (record : Record) (F : DeclaredAggregate) : Prop := SettingsMatch record F.function
/-- コードの条件（Lean、A4）：どの i でも、Lean に渡された入力の値 Vᵢ と集計の出力の値 Gᵢ が数かどうかは、どちらも true と一致する。 -/
abbrev valuesAreNumbers (V : List (List ObservedValue)) (G : List ObservedValue) : Prop :=
  ForEachIndex V G fun vs g => AtMost (vs.all (·.number.isSome)) true ∧ AtMost true (vs.all (·.number.isSome)) ∧ AtMost g.number.isSome true ∧ AtMost true g.number.isSome
/-- コードの条件（Lean、A4）：どの i でも、Lean に渡された集計の出力の値 Gᵢ と、入力の値 Vᵢ から宣言した方法で計算した値との差は、宣言した幅以下である。 -/
abbrev computedAsDeclared (V : List (List ObservedValue)) (F : DeclaredAggregate) (G : List ObservedValue) : Prop :=
  ForEachIndex V G fun vs g => ∀ x ∈ g.number.toList, AtMost |x - F.compute (vs.filterMap (·.number))| F.tolerance
/-- 入力と出力の条件（Lean、A4）：どの i でも、集計値 Gᵢ は、値の集まり Vᵢ を受け取った関数 F の呼び出しの戻り値のどれかと一致する。 -/
abbrev callMaps (record : Record) (V : List (List ObservedValue)) (F : DeclaredAggregate) (G : List ObservedValue) : Prop :=
  ForEachIndex V G fun vs g => ∃ r ∈
    (record.callsWhere F.function.name fun c => ∀ v ∈ vs, (∃ i ∈ c.inputs, ObservedValueMatches v i)).flatMap (·.returned), ObservedValueMatches g r
/-- チェリーピックの条件（GitHub、Agentのログを検証する、一致）：Lean に渡された、評価指標の値がそのまま集計に渡された本番の run の数は、失敗したものも含めて、Lean に渡された本番の run の数と一致する。 -/
abbrev runValuesPassed (record : Record) (F : DeclaredAggregate) : Prop :=
  AtMost (valuesAt record.runValueChecks F.function.name) [record.experimentRunCount] ∧ AtMost [record.experimentRunCount] (valuesAt record.runValueChecks F.function.name)
/-- チェリーピックの条件（Lean、A4）：Lean に渡された本番の run の数は、失敗した run も含めて、宣言した数と一致する。 -/
abbrev runCountMatches (record : Record) (F : DeclaredAggregate) : Prop := AtMost record.experimentRunCount F.runCount ∧ AtMost F.runCount record.experimentRunCount
/-- artifact への記録条件（Lean、A4）：Lean に渡された実験の出力の書き込みの関数は、宣言した関数と一致する。 -/
abbrev outputWritersMatch (record : Record) (F : DeclaredAggregate) : Prop :=
  AtMost (valuesAt record.fileWriters F.outputFile) [F.outputWriters] ∧ AtMost [F.outputWriters] (valuesAt record.fileWriters F.outputFile)
end Aggregates

/-! ### 定義 -/
/-- 評価指標の値の集まり V を、関数 F で集計し、集計値 G を得る。 -/
abbrev Aggregates (record : Record) (V : List (List ObservedValue)) (F : DeclaredAggregate) (G : List ObservedValue) : Prop :=
  CommitCondition record ∧ Aggregates.observed record ∧ Aggregates.recorded record ∧ Aggregates.valueOutput record F G
  ∧ ArgumentsRead record F.function.name ∧ DigestMatches record ∧ Aggregates.readByParser record ∧ Aggregates.passedToLean record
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
/-- artifact への記録条件（公理、A1）：実験のプロセスの統計的評価（関数の名前、引数（設定値）、渡された値、返した値）の値は、OS レベルで観測される。 -/
abbrev observed (record : Record) : Prop := Observed .osLevel record.calls
/-- artifact への記録条件（公理、A2）：実験のプロセスの統計的評価（関数の名前、引数（設定値）、渡された値、返した値）の値は、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := RecordedIn record.artifact record.calls
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop := Observed .parser record.calls
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop := PassedToLean record.calls
/-- コードの条件（Lean、A4）：関数 F のどの呼び出しでも、宣言した引数（設定値）のどれも、Lean に渡された引数（設定値）のどれかと一致する。 -/
abbrev functionMatches (record : Record) (F : DeclaredStatisticalEvaluation) : Prop := SettingsMatch record F.function
/-- 入力と出力の条件（Lean、A4）：どの i でも、結果 Bᵢ は、値の集まり Vᵢ を受け取った関数 F の呼び出しの戻り値のどれかと一致する。 -/
abbrev callMaps (record : Record) (V : List (List ObservedValue)) (F : DeclaredStatisticalEvaluation) (B : List ObservedValue) : Prop :=
  ForEachIndex V B fun vs b => ∃ r ∈
    (record.callsWhere F.function.name fun c => ∀ v ∈ vs, (∃ i ∈ c.inputs, ObservedValueMatches v i)).flatMap (·.returned), ObservedValueMatches b r
/-- チェリーピックの条件（GitHub、Agentのログを検証する、一致）：Lean に渡された、評価指標の値がそのまま統計的評価に渡された本番の run の数は、失敗したものも含めて、Lean に渡された本番の run の数と一致する。 -/
abbrev runValuesPassed (record : Record) (F : DeclaredStatisticalEvaluation) : Prop :=
  AtMost (valuesAt record.runValueChecks F.function.name) [record.experimentRunCount] ∧ AtMost [record.experimentRunCount] (valuesAt record.runValueChecks F.function.name)
/-- チェリーピックの条件（selective inference 検証器、A4）：（複数の候補から選んだ後に検定する場合）Lean に渡された、selective inference 検証器の「選択を条件付けて補正している」の判定は、true と一致する。 -/
abbrev selectionCorrected (record : Record) (F : DeclaredStatisticalEvaluation) : Prop :=
  AtMost F.candidateCount.isSome true ∧ AtMost true F.candidateCount.isSome → AtMost ((record.selectiveChecks.filter (fun k => decide (AtMost k.function F.function.name ∧ AtMost F.function.name k.function))).map (·.corrected)) [true] ∧ AtMost [true] ((record.selectiveChecks.filter (fun k => decide (AtMost k.function F.function.name ∧ AtMost F.function.name k.function))).map (·.corrected))
end EvaluatesStatistically

/-! ### 定義 -/
/-- 評価指標の値の集まり V を、関数 F で統計的に評価し、結果 B を得る。 -/
abbrev EvaluatesStatistically (record : Record) (V : List (List ObservedValue)) (F : DeclaredStatisticalEvaluation) (B : List ObservedValue) : Prop :=
  CommitCondition record ∧ EvaluatesStatistically.observed record ∧ EvaluatesStatistically.recorded record
  ∧ ArgumentsRead record F.function.name ∧ DigestMatches record ∧ EvaluatesStatistically.readByParser record ∧ EvaluatesStatistically.passedToLean record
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
/-- artifact への記録条件（公理、A1）：検索の MCP ツールが受けた値と返した値（MCP ツールの名前、検索の語、返した文献）は、agent の実行環境の hook で観測される。 -/
abbrev searchObserved (record : Record) : Prop := Observed .agentHook record.agentLog.searchResults
/-- artifact への記録条件（公理、A2）：検索の MCP ツールが受けた値と返した値（MCP ツールの名前、検索の語、返した文献）は、GitHub の agent のログに記録される。 -/
abbrev searchRecorded (record : Record) : Prop := RecordedIn record.agentLog record.agentLog.searchResults
/-- artifact への記録条件（公理、A1）：実験の前に取得した文献のファイル（識別子と版、ファイルのチェックサム）の値は、プロセスの外で観測される。 -/
abbrev observed (record : Record) : Prop := Observed .outsideProcess record.literatureDownloads
/-- artifact への記録条件（公理、A2）：実験の前に取得した文献のファイル（識別子と版、ファイルのチェックサム）の値は、artifact に記録される。 -/
abbrev recorded (record : Record) : Prop := RecordedIn record.artifact record.literatureDownloads
/-- artifact からの読み取り条件（公理、A1）：記録された値は、AIRAS のパーサーで観測される。 -/
abbrev readByParser (record : Record) : Prop := Observed .parser record.literatureDownloads
/-- artifact からの読み取り条件（公理、A3）：記録された値は、機械的に Lean に渡される。 -/
abbrev passedToLean (record : Record) : Prop := PassedToLean record.literatureDownloads
/-- 宣言一致の条件（Lean、A4）：宣言した識別子と版は、Lean に渡された識別子と版のどれかと一致する。 -/
abbrev sourceMatches (record : Record) (L : DeclaredLiterature) : Prop :=
  ∃ r ∈ record.literatureDownloads.map (·.source), AtMost L.source r ∧ AtMost r L.source
/-- 宣言一致の条件（Lean、A4）：宣言した文献のどのダウンロードでも、Lean に渡された文献のファイルのチェックサムは、宣言したチェックサムと一致する。 -/
abbrev checksumMatches (record : Record) (L : DeclaredLiterature) : Prop :=
  ∀ d ∈ record.literatureDownloads, AtMost d.source L.source ∧ AtMost L.source d.source → AtMost d.checksum L.checksum ∧ AtMost L.checksum d.checksum
/-- チェリーピックの条件（Agentのログを検証する（ログの改変の検知）、一致）：Lean に渡された、ログの改変の検知の数は、どれも 0 と一致する。 -/
abbrev logIntact (record : Record) : Prop := AgentLogIntact record
/-- チェリーピックの条件（Agentのログを検証する（検索の結果との照合）、一致）：（利用者が文献を渡していない場合）宣言した、使う文献は、Lean に渡された、agent のログにある検索の MCP ツールの結果のどれかと一致する。 -/
abbrev inSearchResults (record : Record) (L : DeclaredLiterature) : Prop :=
  AtMost L.givenByUser false ∧ AtMost false L.givenByUser → ∃ r ∈ record.agentLog.searchResults, AtMost L.source r ∧ AtMost r L.source
/-- チェリーピックの条件（Agentのログを検証する（ブラックリストとの照合、ログの改変の検知）、一致）：Lean に渡された、agent が検索の MCP ツールを通さずに文献を取得した回数は、0 と一致する。 -/
abbrev noRetrievalOutsideSearch (record : Record) : Prop := AtMost record.agentLog.retrievalsOutsideSearch 0 ∧ AtMost 0 record.agentLog.retrievalsOutsideSearch
/-- チェリーピックの条件（Agentのログを検証する（利用者の発言との照合）、一致）：（利用者が文献を渡した場合）宣言した、使う文献（識別子と版）は、Lean に渡された、agent のログにある利用者の発言の URL のどれかと一致する。 -/
abbrev userGiven (record : Record) (L : DeclaredLiterature) : Prop :=
  AtMost L.givenByUser true ∧ AtMost true L.givenByUser → ∃ r ∈ record.agentLog.userUrls, AtMost L.source r ∧ AtMost r L.source
end RetrievesLiterature

/-! ### 定義 -/
/-- AIRAS の検索の MCP ツールから、文献 L を取得する。 -/
abbrev RetrievesLiterature (record : Record) (L : DeclaredLiterature) : Prop :=
  CommitCondition record ∧ RetrievesLiterature.searchObserved record ∧ RetrievesLiterature.searchRecorded record ∧ RetrievesLiterature.observed record ∧ RetrievesLiterature.recorded record
  ∧ DigestMatches record ∧ RetrievesLiterature.readByParser record ∧ RetrievesLiterature.passedToLean record
  ∧ RetrievesLiterature.sourceMatches record L ∧ RetrievesLiterature.checksumMatches record L
  ∧ RetrievesLiterature.logIntact record ∧ RetrievesLiterature.inSearchResults record L
  ∧ RetrievesLiterature.noRetrievalOutsideSearch record ∧ RetrievesLiterature.userGiven record L

/-! ## 文献の参照 -/

/-! ### 信頼性条件の定義 -/
namespace RefersToEntry
/-- 文献の条件（Lean、A4）：宣言した場所について Lean に渡された記載は、宣言した記載と一致する（表の欄、引用した文）。 -/
abbrev contentMatches (record : Record) (L : DeclaredLiterature) (Q : DeclaredEntry) : Prop :=
  AtMost ((record.literatureEntriesOf L.source Q.location).map (·.content)) [Q.content] ∧ AtMost [Q.content] ((record.literatureEntriesOf L.source Q.location).map (·.content))
/-- 文献の条件（Lean、A4）：（表の場合）Lean に渡された表の行と列の見出しは、宣言した意味（対象、指標、条件）と一致する。 -/
abbrev headersMatch (record : Record) (L : DeclaredLiterature) (Q : DeclaredEntry) : Prop :=
  Q.kind = EntryKind.table → AtMost ((record.literatureEntriesOf L.source Q.location).map (·.headers)) [Q.meaning] ∧ AtMost [Q.meaning] ((record.literatureEntriesOf L.source Q.location).map (·.headers))
/-- 文献の条件（LLM as a judge、A4）：（本文の文の場合）Lean に渡された、LLM as a judge の「引用した文は、宣言した意味を支えている」の判定は、pass と一致する。 -/
abbrev sentenceSupportsMeaning (record : Record) (Q : DeclaredEntry) : Prop :=
  Q.kind = EntryKind.sentence → AtMost ((record.literatureJudgementsOf Q.location "meaning").map (·.verdict)) ["pass"] ∧ AtMost ["pass"] ((record.literatureJudgementsOf Q.location "meaning").map (·.verdict))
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
/-- 文献の条件（Lean、A4）：（比べる数の場合）Lean に渡された、この研究のデータ、評価器、指標のうち、文献がその数を出したときのものと違う項目の集まりは、空の集まりと一致する。 -/
abbrev comparisonBasisMatches (record : Record) (Q : DeclaredEntry) (U : DeclaredUse) : Prop :=
  U.purpose = Purpose.comparison → AtMost ((record.literatureComparisonsOf Q.location "comparison").map (·.differingItems)) [[]] ∧ AtMost [[]] ((record.literatureComparisonsOf Q.location "comparison").map (·.differingItems))
/-- 文献の条件（Lean、A4）：（データセット、コードの出典の場合）Lean に渡された、取得元とチェックサム（commit）のうち、文献が示すものと違う項目の集まりは、空の集まりと一致する。 -/
abbrev sourceMatches (record : Record) (Q : DeclaredEntry) (U : DeclaredUse) : Prop :=
  U.purpose = Purpose.source → AtMost ((record.literatureComparisonsOf Q.location "source").map (·.differingItems)) [[]] ∧ AtMost [[]] ((record.literatureComparisonsOf Q.location "source").map (·.differingItems))
/-- 文献の条件（Lean、A4）：（設定値の出典の場合）宣言した設定値は、文献が示す値と一致する。 -/
abbrev settingMatches (Q : DeclaredEntry) (U : DeclaredUse) : Prop := U.purpose = Purpose.setting → AtMost U.value Q.content ∧ AtMost Q.content U.value
/-- 文献の条件（形式化の忠実性検証（LLM as a judge）、一致）：（指標や手法の定義の場合）Lean に渡された、LLM as a judge の「実験コードは、文献が示す定義のとおりに書かれている」の判定は、pass と一致する。 -/
abbrev definitionFollowed (record : Record) (Q : DeclaredEntry) (U : DeclaredUse) : Prop :=
  U.purpose = Purpose.definition → AtMost ((record.literatureJudgementsOf Q.location "definition").map (·.verdict)) ["pass"] ∧ AtMost ["pass"] ((record.literatureJudgementsOf Q.location "definition").map (·.verdict))
/-- 文献の条件（LLM as a judge、A4）：（主張の根拠の場合）Lean に渡された、LLM as a judge の「引用した文は、論文の主張を支えている」の判定は、pass と一致する。 -/
abbrev claimSupported (record : Record) (Q : DeclaredEntry) (U : DeclaredUse) : Prop :=
  U.purpose = Purpose.claim → AtMost ((record.literatureJudgementsOf Q.location "claim").map (·.verdict)) ["pass"] ∧ AtMost ["pass"] ((record.literatureJudgementsOf Q.location "claim").map (·.verdict))
/-- 文献の条件（Lean、A4）：（引用する研究との違いを言う場合）Lean に渡された、宣言の比較があり、この研究の宣言と引用する研究の宣言で違う項目のどれも、宣言した違いの項目のどれかと一致する。 -/
abbrev declarationsDifferOnly (record : Record) (Q : DeclaredEntry) (U : DeclaredUse) : Prop :=
  U.purpose = Purpose.difference → ∃ k ∈ record.literatureComparisonsOf Q.location "declaration",
    ∀ u ∈ k.differingItems, ∃ v ∈ U.differences, AtMost u v ∧ AtMost v u
/-- 文献の条件（Lean、A4）：（引用する研究との違いを言う場合）Lean に渡された、実験コードの比較があり、この研究の実験コードと引用する研究の実験コードで違う項目のどれも、宣言した違いの項目のどれかと一致する。 -/
abbrev codeDiffersOnly (record : Record) (Q : DeclaredEntry) (U : DeclaredUse) : Prop :=
  U.purpose = Purpose.difference → ∃ k ∈ record.literatureComparisonsOf Q.location "code",
    ∀ u ∈ k.differingItems, ∃ v ∈ U.differences, AtMost u v ∧ AtMost v u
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
/-- artifact への記録条件（GitHub、A4）：Lean に渡された、論文のソース、判定の結果を置いた commit、ソースがビルドした commit と同じかどうかは、それぞれ宣言した論文のソース、判定の結果の commit、true と一致する（論文の PDF は、判定の結果を置いた commit 以降で判定の結果を変えていない commit から workflow がビルドしたものである）。 -/
abbrev builtFromJudgedCommit (record : Record) (J : JudgedTargetClaims) (W : DeclaredPaper) : Prop :=
  AtMost record.paperCheck.source W.source ∧ AtMost W.source record.paperCheck.source ∧ AtMost record.paperCheck.judgedCommit J.commit ∧ AtMost J.commit record.paperCheck.judgedCommit ∧
    AtMost record.paperCheck.sourceMatchesBuildCommit true ∧ AtMost true record.paperCheck.sourceMatchesBuildCommit
/-- 工程間の一致の条件（Lean、A4）：Lean に渡された論文の文の数は、1 以上である。 -/
abbrev hasSentences (record : Record) : Prop := AtMost 1 record.paperCheck.sentences.length
/-- 工程間の一致の条件（Lean、A4）：Lean に渡された、ツリーの節（T か C）を指さない論文の文の集まりは、空の集まりと一致する。 -/
abbrev sentencesPointToNodes (record : Record) : Prop := AtMost record.paperCheck.unpointedSentences [] ∧ AtMost [] record.paperCheck.unpointedSentences
/-- 工程間の一致の条件（Lean、A4）：Lean に渡された、論文に埋め込まれた値のチェックサムは、判定の値のファイルの値のチェックサムと一致する。 -/
abbrev embeddedValuesMatch (record : Record) : Prop :=
  List.Forall₂ (fun a b => AtMost a b ∧ AtMost b a) record.paperCheck.embeddedValueChecksums record.paperCheck.judgedValueChecksums
/-- 工程間の一致の条件（Lean、A4）：Lean に渡された、論文の宣言の値のうち、文が指す節の下の C が使う宣言のものでない値の集まりは、空の集まりと一致する。 -/
abbrev declaredValuesBound (record : Record) : Prop := AtMost record.paperCheck.unboundDeclaredValues.length 0 ∧ AtMost 0 record.paperCheck.unboundDeclaredValues.length
/-- 工程間の一致の条件（Lean、A4）：Lean に渡された、本文に埋め込み以外で書かれた数の集まりは、空の集まりと一致する。 -/
abbrev noWrittenNumbers (record : Record) : Prop := AtMost record.paperCheck.writtenNumbers [] ∧ AtMost [] record.paperCheck.writtenNumbers
/-- 工程間の一致の条件（LLM as a judge、A4）：論文のどの文でも、Lean に渡された、LLM as a judge の「文が指す節の意味のとおりに書かれている」の判定は、pass と一致する。 -/
abbrev judgedPass (record : Record) : Prop :=
  ∀ s ∈ record.paperCheck.sentences, AtMost ((record.paperJudgements.filter (fun j => decide (AtMost j.sentence s.1 ∧ AtMost s.1 j.sentence))).map (·.verdict)) ["pass"] ∧ AtMost ["pass"] ((record.paperJudgements.filter (fun j => decide (AtMost j.sentence s.1 ∧ AtMost s.1 j.sentence))).map (·.verdict))
/-- チェリーピックの条件（Lean、A4）：宣言したメインの主張は、Lean に渡された、論文の文が指す節のどれかと一致する。 -/
abbrev mainClaimStated (record : Record) (W : DeclaredPaper) : Prop :=
  ∃ r ∈ record.paperCheck.sentences.map (·.2), AtMost W.mainClaim r ∧ AtMost r W.mainClaim
/-- チェリーピックの条件（Lean、A4）：偽の節を指すどの文も、Lean に渡された、否定の形で書かれた文のどれかと一致する。 -/
abbrev falseNodesNegated (record : Record) : Prop :=
  ∀ s ∈ record.paperCheck.sentences, (∃ n ∈ record.paperCheck.falseNodes, AtMost s.2 n ∧ AtMost n s.2) →
    ∃ r ∈ record.paperCheck.negatedSentences, AtMost s.1 r ∧ AtMost r s.1
/-- チェリーピックの条件（GitHub、A4）：Lean に渡された、main の書き換え（force push と削除）の回数は、0 と一致する。 -/
abbrev mainNotRewritten (record : Record) : Prop := AtMost record.paperCheck.mainRewriteCount 0 ∧ AtMost 0 record.paperCheck.mainRewriteCount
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
