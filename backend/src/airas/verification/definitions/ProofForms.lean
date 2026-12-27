import Mathlib
import CodeSpecificationTemplate

/-! 実験コードが仕様 S のとおりであることの、定理の形。定理は、部品の形（Implements）か、つなぎの形（CallsAsSpecified）で書く。
m は、実験コードの計算の型（Rust から変換した Lean では Result）。 -/

namespace Specifications

/-- 一致の意味 1: 読んだ値が、ちょうど同じ -/
def Exactly {Y O : Type} (read : Y → O) (y : Y) (o : O) : Prop := read y = o

/-- 一致の意味 2: 読んだ整数 ÷ 10^digits との差が、最後の桁の 1 つ分以下 -/
def Within {Y : Type} (digits : ℕ) (read : Y → ℕ) (y : Y) (o : ℝ) : Prop :=
  |(read y : ℝ) / 10 ^ digits - o| ≤ 1 / 10 ^ digits

/-- 部品: どの引数でも、値が返ったなら、正本の値と一致する -/
def Implements {m : Type → Type} [Monad m] {X Y : Type} (S : Specification) (rust : X → m Y) (input : X → S.Input)
    (agrees : Y → S.Output → Prop) : Prop :=
  ∀ x y, rust x = pure y → agrees y (S.behavior S.configuration (input x))

/-! ここから下の、中身の分からない関数の道具は、証明のファイルだけで使う。正本は、これを知らずに、手順だけを書く。 -/

/-- 中身の分からない関数の、返すものと、呼び出し履歴 -/
structure OpaqueFunctions (Call : Type) (Answer : Call → Type) where
  /-- 何回目の呼び出しに、何を返すか。何が返ってきてもよい、と言うための変数で、返るものについては何も言わない -/
  answers : ℕ → (c : Call) → Answer c
  /-- 呼んだ関数と渡した値を、呼んだ順に並べたもの -/
  history : List Call

variable {Call : Type} {Answer : Call → Type}

/-- 中身の分からない関数を 1 回呼ぶ。呼んだ関数と渡した値を、履歴の最後に足す -/
def callOpaqueFunction (c : Call) : StateM (OpaqueFunctions Call Answer) (Answer c) := fun s =>
  (s.answers s.history.length c, { s with history := s.history ++ [c] })

/-- 手順を最初から進めたときの、呼び出し履歴 -/
def callHistory {m : Type → Type} [Monad m] {Y : Type}
    (steps : OpaqueFunctions Call Answer → m (Y × OpaqueFunctions Call Answer))
    (answers : ℕ → (c : Call) → Answer c) : m (List Call) := do
  let (_, after) ← steps ⟨answers, []⟩
  return after.history

/-- つなぎ: 中身の分からない関数を、正本と同じ順番で呼び、正本と同じ値を渡している。
呼んだ関数が何を返しても成り立つ。Rust が最後まで進んだ場合についてだけ言う。 -/
def CallsAsSpecified {m : Type → Type} [Monad m] {X Y O : Type}
    (rust : X → OpaqueFunctions Call Answer → m (Y × OpaqueFunctions Call Answer))
    (specified : X → StateM (OpaqueFunctions Call Answer) O) : Prop :=
  ∀ x answers list, callHistory (rust x) answers = pure list → list = callHistory (specified x) answers

end Specifications
