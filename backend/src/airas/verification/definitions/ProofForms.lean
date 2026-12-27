import Mathlib
import CodeSpecificationTemplate

/-! 実験コードが仕様 S のとおりであることの、定理の形。定理は、部品の形（Implements）か、つなぎの形（Follows）で書く。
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

/-- つなぎ: どの引数でも、いつでも正本と同じ -/
def Follows {m : Type → Type} [Monad m] {X Y O : Type} (rust : X → m Y) (specified : X → m O) (output : O → Y) : Prop :=
  Function.Injective output ∧ ∀ x, rust x = (specified x >>= fun o => pure (output o))

/-- 部品: 自分の定理を持つ関数。定理が無ければ、つなぎに渡せない -/
structure Part {m : Type → Type} [Monad m] {X Y : Type} (S : Specification) (input : X → S.Input)
    (agrees : Y → S.Output → Prop) where
  call : X → m Y
  correct : Implements S call input agrees

end Specifications
