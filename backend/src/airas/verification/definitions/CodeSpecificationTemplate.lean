namespace Specifications

/-- 実験コードの場所。どの版かは、宣言の commit で決まる。inputs は、仕様の入力に当たる引数の名前を、順に並べたもの。設定値の引数は、入れない。 -/
structure CodeLocation where
  file : String
  function : String
  inputs : List String

/-- 仕様のテンプレート。構成、インターフェース（入力、出力、その範囲）、振る舞いを持つ。
構成は、何を使うか。振る舞いは、構成と入力から出力を決めるロジック（ライブラリの部品は Library の公理として呼ぶ）。
location は、そのロジックを実装した実験コードの場所。 -/
structure Specification where
  Configuration : Type
  configuration : Configuration
  Input : Type
  Output : Type
  inputRange : Configuration → Input → Prop
  outputRange : Configuration → Output → Prop
  behavior : Configuration → Input → Output
  location : CodeLocation

end Specifications
