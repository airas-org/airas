import MlReliabilityConditions.Types

namespace MlReliabilityConditions

/-! ## 公理 A1〜A4 -/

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
opaque A_Observed {α : Type} (way : ObservationWay) (value : α) : Prop

/-- A1 の文：どの値も、W で観測される。 -/
axiom observed {α : Type} (way : ObservationWay) (value : α) : A_Observed way value

/-- A2（公理）：X の値は、K に記録される。 -/
opaque A_RecordedIn {σ α : Type} (store : σ) (value : α) : Prop

/-- A2 の文：どの値も、K に記録される。 -/
axiom recordedIn {σ α : Type} (store : σ) (value : α) : A_RecordedIn store value

/-- 論理検証器（A3 の L）。命題の真偽を、論理の規則のとおりに機械的に判定するもの。 -/
inductive LogicVerifier where
  /-- Lean -/
  | lean

/-- A3（公理）：X の値は、機械的に論理検証器 L に渡される。 -/
opaque A_PassedToLogicVerifier {α : Type} (verifier : LogicVerifier) (value : α) : Prop

/-- A3 の文：どの値も、機械的に論理検証器 L に渡される。 -/
axiom passedToLogicVerifier {α : Type} (verifier : LogicVerifier) (value : α) : A_PassedToLogicVerifier verifier value

/-- A4：X は、Y 以下である。X と Y は同一の空間の要素で、その空間では反射律と反対称律が成り立つ。 -/
abbrev A_AtMost {α : Type} [LE α] [@Std.Refl α (· ≤ ·)] [@Std.Antisymm α (· ≤ ·)] (x y : α) : Prop := x ≤ y

/-! ## 定義を持たない記号 -/

/-- 図の場所 location から読んだ値は、記載 content と一致する。 -/
opaque FigureValueRead (location content : String) : Prop

end MlReliabilityConditions
