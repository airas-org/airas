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

/-- 中身の分からない関数とのやりとり。正本（Specifications の下）も、これを使って書く -/
structure Outside (Call : Type) (Answer : Call → Type) where
  /-- 何回目の呼び出しに、何が返ってくるか -/
  answers : ℕ → (c : Call) → Answer c
  /-- 呼んだ関数と渡した値を、呼んだ順に並べたもの -/
  calls : List Call

variable {Call : Type} {Answer : Call → Type}

/-- 中身の分からない関数を呼び、呼んだことを記録する -/
def ask (c : Call) : StateM (Outside Call Answer) (Answer c) := fun s =>
  (s.answers s.calls.length c, { s with calls := s.calls ++ [c] })

/-- 手順を最初から進めたときの、呼んだ関数と渡した値の並び -/
def calls {m : Type → Type} [Monad m] {Y : Type} (steps : Outside Call Answer → m (Y × Outside Call Answer))
    (answers : ℕ → (c : Call) → Answer c) : m (List Call) := do
  let (_, after) ← steps ⟨answers, []⟩
  return after.calls

/-- つなぎ: 中身の分からない関数を、正本と同じ順番で呼び、正本と同じ値を渡している。
呼んだ関数が何を返しても成り立つ。Rust が最後まで進んだ場合についてだけ言う。 -/
def CallsAsSpecified {m : Type → Type} [Monad m] {X Y O : Type}
    (rust : X → Outside Call Answer → m (Y × Outside Call Answer)) (specified : X → StateM (Outside Call Answer) O) : Prop :=
  ∀ x answers list, calls (rust x) answers = pure list → list = calls (specified x) answers

end Specifications
