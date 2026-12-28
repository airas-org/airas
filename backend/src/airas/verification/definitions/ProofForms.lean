import Mathlib
import CodeSpecificationTemplate

/-! 実験コードが仕様 S のとおりであることの、定理の形。定理は、部品の形（ImplementationContract）、境目の形（InterfaceContract）、
つなぎの形（PipelineContract）のどれかで書く。m は、実験コードの計算の型（Rust から変換した Lean では Result）。 -/

namespace Specifications

/-- 一致の意味 1: 読んだ値が、ちょうど同じ -/
def Exactly {Y O : Type} (read : Y → O) (y : Y) (o : O) : Prop := read y = o

/-- 一致の意味 2: 読んだ整数 ÷ 10^digits との差が、最後の桁の 1 つ分以下 -/
def Within {Y : Type} (digits : ℕ) (read : Y → ℕ) (y : Y) (o : ℝ) : Prop :=
  |(read y : ℝ) / 10 ^ digits - o| ≤ 1 / 10 ^ digits

/-- 部品（中身の分からない関数を呼ばない関数）: どの引数でも、値が返ったなら、正本の値と一致する -/
def ImplementationContract {m : Type → Type} [Monad m] {X Y : Type} (S : Specification) (rust : X → m Y) (input : X → S.Input)
    (agrees : Y → S.Output → Prop) : Prop :=
  ∀ x y, rust x = pure y → agrees y (S.behavior S.configuration (input x))

/-- 「wrapper は、受け取った値を、そのままの順で outside に渡し、その結果と、変えていない self を返す」の式。引数の数だけ ∀ を重ねる -/
class PassesThrough (Self W F : Type) where
  holds : Self → W → F → Prop

instance {m : Type → Type} [Monad m] {Self Y : Type} : PassesThrough Self (m (Y × Self)) (m Y) where
  holds self wrapper outside := wrapper = outside >>= fun y => pure (y, self)

instance {Self A W F : Type} [PassesThrough Self W F] : PassesThrough Self (A → W) (A → F) where
  holds self wrapper outside := ∀ a, PassesThrough.holds self (wrapper a) (outside a)

/-- 境目（中身の分からない関数 outside を包む、trait の実装のメソッド wrapper）: 受け取った値を、そのままの順で outside に渡し、その結果をそのまま返す。
wrapper と outside には、関数の名前をそのまま書く。 -/
def InterfaceContract {Self W F : Type} [PassesThrough Self W F] (wrapper : Self → W) (outside : F) : Prop :=
  ∀ self, PassesThrough.holds self (wrapper self) outside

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

/-- つなぎ（部品と境目を、順に呼ぶ関数）: 中身の分からない関数を、正本と同じ順番で呼び、正本と同じ値を渡し、返す値は、正本が同じ応答から作る値と一致する。
呼んだ関数が何を返しても成り立つ。Rust が値を返した場合についてだけ言う。途中の履歴 before から始められ、進んだ後の after（履歴と、これから返るもの）が
正本と同じだと言うので、別のつなぎの定理の中で、続きの呼び出しの前に使える。 -/
def PipelineContract {m : Type → Type} [Monad m] {X Y O : Type}
    (rust : X → OpaqueFunctions Call Answer → m (Y × OpaqueFunctions Call Answer))
    (specified : X → StateM (OpaqueFunctions Call Answer) O) (agrees : Y → O → Prop) : Prop :=
  ∀ x before y after, rust x before = pure (y, after) →
    after = (specified x before).2 ∧ agrees y (specified x before).1

end Specifications
