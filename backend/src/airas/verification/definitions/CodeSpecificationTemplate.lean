namespace Specifications

/-- 仕様のテンプレート。構成、インターフェース（入力、出力、その範囲）、振る舞いを持つ。
構成は、何を使うか。振る舞いは、構成と入力から出力を決めるロジック（ライブラリの部品は Library の公理として呼ぶ。別のファイルに書いた定義を、名前で呼んでよい）。
どのコードが実装したかは書かない（実装の宣言 DeclaredImplementation が、仕様を名前で指す）。 -/
structure Specification where
  /-- 仕様の出どころの場所（文献の記載の場所と同じ書き方）。自分で書いた仕様なら空 -/
  origin : String
  Configuration : Type
  configuration : Configuration
  Input : Type
  Output : Type
  inputRange : Configuration → Input → Prop
  outputRange : Configuration → Output → Prop
  behavior : Configuration → Input → Output

end Specifications
