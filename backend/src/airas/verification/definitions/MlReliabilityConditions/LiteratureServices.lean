/-! 文献の取得元として認める、外部サービスの送り先。これを見る信頼性条件は、まだ無い。
外部サービスを足すときは、ここに足す。参照したページの URL と、読んだ日を、コメントに書く。 -/

namespace MlReliabilityConditions.LiteratureServices

-- arXiv の原稿（e-print）。送り先の後ろに、識別子と版が付く。
-- https://info.arxiv.org/help/mimetypes.html（Source files の /e-print/ID。2026-12-22 に読んだ）
def arxivEprint : String := "https://arxiv.org/e-print/"

/-- 文献の取得元として認める、外部サービスの送り先。 -/
def sources : List String := [arxivEprint]

end MlReliabilityConditions.LiteratureServices
