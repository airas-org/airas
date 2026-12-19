import MlReliabilityConditions.Axioms

namespace MlReliabilityConditions

/-! ## A から作るもの（B）

どの R も、A1〜A4 のどれか、または B に引数を渡したものである。R の前には、「どの…でも」（∀）、「どれかの…で」（∃）、
「どの i でも」（ForEachIndex）、「（…の場合）」（→）を置くことがある。
比べる値の型は変えない。構造体と並びは、フィールドごと、何番目ごとに一致で比べる。
「X は Y に含まれる」は「X は Y のどれかと一致する」（∃ と一致）、「X は Y に含まれない」は「X は Y のどれとも一致しない」と書く。
並びを問わない一致は、どの値でも、その値と一致するものの数が一致する、と書く。 -/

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

/-- 計算機の値 x と y は、OS の名前と版、カーネルのリリース、CPU の型と命令セット、物理コア数、論理 CPU 数、メモリ、GPU の名前、ノード数が、どれも一致する。 -/
abbrev EnvironmentMatches (x y : Environment) : Prop :=
  AtMost x.osName y.osName ∧ AtMost y.osName x.osName ∧ AtMost x.osVersion y.osVersion ∧ AtMost y.osVersion x.osVersion ∧ AtMost x.kernelRelease y.kernelRelease ∧ AtMost y.kernelRelease x.kernelRelease
    ∧ AtMost x.cpuModel y.cpuModel ∧ AtMost y.cpuModel x.cpuModel ∧ AtMost x.cpuArchitecture y.cpuArchitecture ∧ AtMost y.cpuArchitecture x.cpuArchitecture
    ∧ AtMost x.physicalCoreCount y.physicalCoreCount ∧ AtMost y.physicalCoreCount x.physicalCoreCount ∧ AtMost x.logicalCpuCount y.logicalCpuCount ∧ AtMost y.logicalCpuCount x.logicalCpuCount
    ∧ AtMost x.memoryGibibytes y.memoryGibibytes ∧ AtMost y.memoryGibibytes x.memoryGibibytes ∧ AtMost x.gpuNames y.gpuNames ∧ AtMost y.gpuNames x.gpuNames ∧ AtMost x.nodeCount y.nodeCount ∧ AtMost y.nodeCount x.nodeCount

/-- 並列数 x と y は、スレッド数、プロセス数、GPU の数が、どれも一致する。 -/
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

/-- どの i でも、xs の i 番目と ys の i 番目は P に合う（xs と ys は同じ数だけある）。 -/
abbrev ForEachIndex {α β : Type} (xs : List α) (ys : List β) (P : α → β → Prop) : Prop :=
  AtMost xs.length ys.length ∧ AtMost ys.length xs.length ∧ ∀ p ∈ xs.zip ys, P p.1 p.2

/-- どの i でも、xs、ys、zs の i 番目は P に合う（3 つは同じ数だけある）。 -/
abbrev ForEachIndex₃ {α β γ : Type} (xs : List α) (ys : List β) (zs : List γ) (P : α → β → γ → Prop) : Prop :=
  AtMost xs.length ys.length ∧ AtMost ys.length xs.length ∧ AtMost ys.length zs.length ∧ AtMost zs.length ys.length ∧ ∀ p ∈ (xs.zip ys).zip zs, P p.1.1 p.1.2 p.2

end MlReliabilityConditions
