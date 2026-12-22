import MlReliabilityConditions.Types
import MlReliabilityConditions.Axioms
import MlReliabilityConditions.LogicalPredicates
import MlReliabilityConditions.ProcessPredicates
import MlReliabilityConditions.MachineTypes
import MlReliabilityConditions.LlmServices
import MlReliabilityConditions.LiteratureServices
/-! ML研究の信頼性条件（docs/ml_reliability_conditions.md）を、Lean で定義したもの。研究によらない。

型（Types）、公理 A1〜A4（Axioms）、A から作るもの B（LogicalPredicates）、R の中で使う補助の定義と信頼性条件と定義（ProcessPredicates）に分け、この順に前のものを import する。
計算機の種類の値（MachineTypes）は、提供元の公表と、これまでの記録で更新するので、別のファイルに置く。LLM の外部サービスの送り先（LlmServices）と、文献の取得元の外部サービスの送り先（LiteratureServices）も、足していくので、別のファイルに置く。 -/
