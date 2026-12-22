import MlReliabilityConditions.Axioms

namespace MlReliabilityConditions

/-! ## A から作るもの（B）

どの R も、A1〜A4 のどれか、または B に引数を渡したものである。R の前には、「どの…でも」（∀）、「どれかの…で」（∃）、
「どの i でも」（ForEachIndex）、「（…の場合）」（→）を置くことがある。
比べる値の型は変えない。構造体と並びは、フィールドごと、何番目ごとに一致で比べる。
「X は Y に含まれる」は「X は Y のどれかと一致する」（∃ と一致）、「X は Y に含まれない」は「X は Y のどれとも一致しない」と書く。
並びを問わない一致は、どの値でも、その値と一致するものの数が一致する、と書く。 -/

/-- B（一致）：X は、Y と一致する。X ≤ Y であり、Y ≤ X である（A4 の両向き）。X = Y と同じ（matches_iff_eq）。 -/
abbrev B_Matches {α : Type} [LE α] [@Std.Refl α (· ≤ ·)] [@Std.Antisymm α (· ≤ ·)] (x y : α) : Prop :=
  A_AtMost x y ∧ A_AtMost y x

-- 大きな型（組の並びの Option など）だと、一致の両向きのまとまりで型クラスの探索が大きさの上限を超えるので、型によらずに置く
instance (priority := high) {α : Type} [LE α] [@Std.Refl α (· ≤ ·)] [@Std.Antisymm α (· ≤ ·)] [DecidableLE α] (x y : α) : Decidable (B_Matches x y) :=
  inferInstanceAs (Decidable (A_AtMost x y ∧ A_AtMost y x))

/-- x と y は、どちらも値が無いか、どちらも値があって一致する。 -/
abbrev OptionMatches {α : Type} [LE α] [@Std.Refl α (· ≤ ·)] [@Std.Antisymm α (· ≤ ·)] (x y : Option α) : Prop :=
  match x, y with
  | none, none => True
  | some a, some b => A_AtMost a b ∧ A_AtMost b a
  | _, _ => False

instance {α : Type} [LE α] [@Std.Refl α (· ≤ ·)] [@Std.Antisymm α (· ≤ ·)] [DecidableLE α] (x y : Option α) : Decidable (OptionMatches x y) :=
  match x, y with
  | none, none => isTrue trivial
  | some a, some b => inferInstanceAs (Decidable (A_AtMost a b ∧ A_AtMost b a))
  | none, some _ => isFalse id
  | some _, none => isFalse id

/-- 記録した値 x と y は、場所、チェックサム、数の値、項目の名前が、どれも一致する。 -/
abbrev ObservedValueMatches (x y : ObservedValue) : Prop :=
  A_AtMost x.location y.location ∧ A_AtMost y.location x.location ∧ OptionMatches x.checksum y.checksum ∧ OptionMatches x.number y.number
    ∧ A_AtMost x.fields y.fields ∧ A_AtMost y.fields x.fields

/-- データとプロンプトの組の並び xs と ys は、同じ数だけあり、どの番目の組も、データの値どうし、プロンプトどうしが一致する。 -/
abbrev PromptPairsMatch (xs ys : List (List ObservedValue × ObservedValue)) : Prop :=
  List.Forall₂ (fun x y => List.Forall₂ ObservedValueMatches x.1 y.1 ∧ ObservedValueMatches x.2 y.2) xs ys

/-- 項目 x と y は、名前、型、件数、1 件の形が、どれも一致する。 -/
abbrev FieldMatches (x y : Field) : Prop :=
  A_AtMost x.name y.name ∧ A_AtMost y.name x.name ∧ A_AtMost x.type y.type ∧ A_AtMost y.type x.type ∧ A_AtMost x.count y.count ∧ A_AtMost y.count x.count ∧ A_AtMost x.shape y.shape ∧ A_AtMost y.shape x.shape

/-- ファイル x と y は、場所とチェックサムが一致する。 -/
abbrev ObservedFileMatches (x y : ObservedFile) : Prop := A_AtMost x.location y.location ∧ A_AtMost y.location x.location ∧ A_AtMost x.checksum y.checksum ∧ A_AtMost y.checksum x.checksum

/-- データセットのファイル x と y は、場所、チェックサム、項目、パス、フォルダ、行が、どれも一致する。 -/
abbrev ObservedDatasetFileMatches (x y : ObservedDatasetFile) : Prop :=
  A_AtMost x.location y.location ∧ A_AtMost y.location x.location ∧ A_AtMost x.checksum y.checksum ∧ A_AtMost y.checksum x.checksum ∧ A_AtMost x.kind y.kind ∧ A_AtMost y.kind x.kind ∧ List.Forall₂ FieldMatches x.fields y.fields
    ∧ A_AtMost x.path y.path ∧ A_AtMost y.path x.path ∧ A_AtMost x.folder y.folder ∧ A_AtMost y.folder x.folder ∧ A_AtMost x.rows y.rows ∧ A_AtMost y.rows x.rows

/-- 呼び出し x と y は、関数、引数（設定値、数の設定値、渡された値）、戻り値、例外、読んだもの、書いたもの、乱数、プロセス、順番、引数が読めたかどうかが、どれも一致する。 -/
abbrev CallMatches (x y : Call) : Prop :=
  A_AtMost x.function y.function ∧ A_AtMost y.function x.function ∧ List.Forall₂ (fun a b => A_AtMost a b ∧ A_AtMost b a) x.settings y.settings
    ∧ List.Forall₂ (fun a b => A_AtMost a b ∧ A_AtMost b a) x.numericSettings y.numericSettings ∧ List.Forall₂ ObservedValueMatches x.arguments y.arguments
    ∧ List.Forall₂ ObservedValueMatches x.returned y.returned ∧ A_AtMost x.raised y.raised ∧ A_AtMost y.raised x.raised
    ∧ List.Forall₂ ObservedValueMatches x.reads y.reads ∧ List.Forall₂ ObservedValueMatches x.writes y.writes
    ∧ OptionMatches x.seed y.seed ∧ OptionMatches x.generator y.generator
    ∧ A_AtMost x.process y.process ∧ A_AtMost y.process x.process ∧ A_AtMost x.order y.order ∧ A_AtMost y.order x.order ∧ A_AtMost x.argumentsRead y.argumentsRead ∧ A_AtMost y.argumentsRead x.argumentsRead

-- 一致が 13 個の論理積で、型クラスの探索が大きさの上限を超えるので、置く
instance (x y : Call) : Decidable (CallMatches x y) := by unfold CallMatches; exact inferInstance

/-- 層 x と y は、種類と大きさが一致する。 -/
abbrev LayerMatches (x y : Layer) : Prop := A_AtMost x.kind y.kind ∧ A_AtMost y.kind x.kind ∧ A_AtMost x.size y.size ∧ A_AtMost y.size x.size

/-- 計算機の値 x と y は、OS の名前と版、カーネルのリリース、CPU の型と命令セット、物理コア数、論理 CPU 数、メモリ、GPU の名前、ノード数が、どれも一致する。 -/
abbrev EnvironmentMatches (x y : Environment) : Prop :=
  A_AtMost x.osName y.osName ∧ A_AtMost y.osName x.osName ∧ A_AtMost x.osVersion y.osVersion ∧ A_AtMost y.osVersion x.osVersion ∧ A_AtMost x.kernelRelease y.kernelRelease ∧ A_AtMost y.kernelRelease x.kernelRelease
    ∧ A_AtMost x.cpuModel y.cpuModel ∧ A_AtMost y.cpuModel x.cpuModel ∧ A_AtMost x.cpuArchitecture y.cpuArchitecture ∧ A_AtMost y.cpuArchitecture x.cpuArchitecture
    ∧ A_AtMost x.physicalCoreCount y.physicalCoreCount ∧ A_AtMost y.physicalCoreCount x.physicalCoreCount ∧ A_AtMost x.logicalCpuCount y.logicalCpuCount ∧ A_AtMost y.logicalCpuCount x.logicalCpuCount
    ∧ A_AtMost x.memoryGibibytes y.memoryGibibytes ∧ A_AtMost y.memoryGibibytes x.memoryGibibytes ∧ A_AtMost x.gpuNames y.gpuNames ∧ A_AtMost y.gpuNames x.gpuNames ∧ A_AtMost x.nodeCount y.nodeCount ∧ A_AtMost y.nodeCount x.nodeCount

/-- 計算機の値 x は、計算機の種類 t と、OS の名前と版、CPU の命令セット、論理 CPU 数、メモリ、GPU の名前、ノード数が、どれも一致し、CPU の型と物理コア数が、t の CPU のどれかと一致する。 -/
abbrev MachineTypeMatches (x : Environment) (t : MachineType) : Prop :=
  A_AtMost x.osName t.osName ∧ A_AtMost t.osName x.osName ∧ A_AtMost x.osVersion t.osVersion ∧ A_AtMost t.osVersion x.osVersion
    ∧ A_AtMost x.cpuArchitecture t.cpuArchitecture ∧ A_AtMost t.cpuArchitecture x.cpuArchitecture ∧ A_AtMost x.logicalCpuCount t.logicalCpuCount ∧ A_AtMost t.logicalCpuCount x.logicalCpuCount
    ∧ A_AtMost x.memoryGibibytes t.memoryGibibytes ∧ A_AtMost t.memoryGibibytes x.memoryGibibytes ∧ A_AtMost x.gpuNames t.gpuNames ∧ A_AtMost t.gpuNames x.gpuNames ∧ A_AtMost x.nodeCount t.nodeCount ∧ A_AtMost t.nodeCount x.nodeCount
    ∧ ∃ c ∈ t.publishedCpus ++ t.recordedCpus, A_AtMost x.cpuModel c.model ∧ A_AtMost c.model x.cpuModel ∧ A_AtMost x.physicalCoreCount c.physicalCoreCount ∧ A_AtMost c.physicalCoreCount x.physicalCoreCount

/-- 並列数 x と y は、スレッド数、プロセス数、GPU の数が、どれも一致する。 -/
abbrev ParallelismMatches (x y : Parallelism) : Prop :=
  A_AtMost x.threadCount y.threadCount ∧ A_AtMost y.threadCount x.threadCount ∧ A_AtMost x.processCount y.processCount ∧ A_AtMost y.processCount x.processCount ∧ A_AtMost x.gpuCount y.gpuCount ∧ A_AtMost y.gpuCount x.gpuCount

/-- B（未満）：X は、Y 未満である。X ≤ Y であり、Y ≤ X ではない。X ≤ Y であり、B1(X, Y) ではない、と同じ（lessThan_iff_atMost_and_not_matches）。 -/
abbrev B_LessThan {α : Type} [LE α] [@Std.Refl α (· ≤ ·)] [@Std.Antisymm α (· ≤ ·)] (x y : α) : Prop := A_AtMost x y ∧ ¬ A_AtMost y x

/-- B（範囲）：T は、L 以上 H 以下である。 -/
abbrev B_InRange {α : Type} [LE α] [@Std.Refl α (· ≤ ·)] [@Std.Antisymm α (· ≤ ·)] (l t h : α) : Prop := A_AtMost l t ∧ A_AtMost t h

/-- 一致は、反射律と反対称律から、等しいことと同じになる。 -/
theorem matches_iff_eq {α : Type} [LE α] [@Std.Refl α (· ≤ ·)] [@Std.Antisymm α (· ≤ ·)] (x y : α) : B_Matches x y ↔ x = y :=
  ⟨fun h => Std.Antisymm.antisymm x y h.1 h.2,
   fun h => h ▸ ⟨Std.Refl.refl (r := fun a b : α => a ≤ b) x, Std.Refl.refl (r := fun a b : α => a ≤ b) x⟩⟩

/-- 未満は、以下であって一致しないことと同じである。 -/
theorem lessThan_iff_atMost_and_not_matches {α : Type} [LE α] [@Std.Refl α (· ≤ ·)] [@Std.Antisymm α (· ≤ ·)] (x y : α) :
    B_LessThan x y ↔ A_AtMost x y ∧ ¬ B_Matches x y :=
  ⟨fun h => ⟨h.1, fun m => h.2 m.2⟩, fun h => ⟨h.1, fun yx => h.2 ⟨h.1, yx⟩⟩⟩

/-- 行の並び a と b は、どの行でも、その行とハッシュが一致するものの数が同じである。 -/
def SameRows (a b : List Row) : Prop :=
  ∀ u ∈ a ++ b, A_AtMost (a.countP fun v => decide (A_AtMost u.hash v.hash ∧ A_AtMost v.hash u.hash)) (b.countP fun v => decide (A_AtMost u.hash v.hash ∧ A_AtMost v.hash u.hash)) ∧ A_AtMost (b.countP fun v => decide (A_AtMost u.hash v.hash ∧ A_AtMost v.hash u.hash)) (a.countP fun v => decide (A_AtMost u.hash v.hash ∧ A_AtMost v.hash u.hash))

instance (a b : List Row) : Decidable (SameRows a b) := by unfold SameRows; exact inferInstance

/-- どの i でも、xs の i 番目と ys の i 番目は P に合う（xs と ys は同じ数だけある）。 -/
abbrev ForEachIndex {α β : Type} (xs : List α) (ys : List β) (P : α → β → Prop) : Prop :=
  A_AtMost xs.length ys.length ∧ A_AtMost ys.length xs.length ∧ ∀ p ∈ xs.zip ys, P p.1 p.2

/-- どの i でも、xs、ys、zs の i 番目は P に合う（3 つは同じ数だけある）。 -/
abbrev ForEachIndex₃ {α β γ : Type} (xs : List α) (ys : List β) (zs : List γ) (P : α → β → γ → Prop) : Prop :=
  A_AtMost xs.length ys.length ∧ A_AtMost ys.length xs.length ∧ A_AtMost ys.length zs.length ∧ A_AtMost zs.length ys.length ∧ ∀ p ∈ (xs.zip ys).zip zs, P p.1.1 p.1.2 p.2

end MlReliabilityConditions
