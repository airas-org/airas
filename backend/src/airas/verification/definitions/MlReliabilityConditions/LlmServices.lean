/-! 公理として置く信頼性条件（CallsLlm.modelsMatchReturned）を認める、LLM の外部サービスの送り先。
外部サービスを足すときは、ここに足す。参照したページの URL と、読んだ日を、コメントに書く。 -/

namespace MlReliabilityConditions.LlmServices

-- OpenAI の API（chat completions）。
-- https://raw.githubusercontent.com/openai/openai-openapi/master/openapi.yaml（servers の url。2026-12-22 に読んだ）
-- https://developers.openai.com/api/reference/resources/chat（post /chat/completions。2026-12-22 に読んだ）
def openaiChatCompletions : String := "https://api.openai.com/v1/chat/completions"

-- Anthropic の API（OpenAI 互換の chat completions）。
-- https://platform.claude.com/docs/en/cli-sdks-libraries/libraries/openai-sdk（base_url と POST /v1/chat/completions。2026-12-22 に読んだ）
def anthropicChatCompletions : String := "https://api.anthropic.com/v1/chat/completions"

-- Google の Gemini API（OpenAI 互換の chat completions）。
-- https://aistudio.google.com/docs/openai（curl の例の URL。https://ai.google.dev/gemini-api/docs/openai から移る。2026-12-22 に読んだ）
def googleChatCompletions : String := "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"

-- OpenRouter の API（chat completions）。
-- https://openrouter.ai/docs/api-reference/chat-completion（servers の url と post /chat/completions。2026-12-22 に読んだ）
def openrouterChatCompletions : String := "https://openrouter.ai/api/v1/chat/completions"

-- Vercel AI Gateway の API（OpenAI 互換の chat completions）。
-- https://vercel.com/docs/ai-gateway/sdks-and-apis/openai-chat-completions（curl の例の URL。2026-12-22 に読んだ）
def vercelAiGatewayChatCompletions : String := "https://ai-gateway.vercel.sh/v1/chat/completions"

/-- 公理として置く信頼性条件を認める、外部サービスの送り先。 -/
def endpoints : List String := [openaiChatCompletions, anthropicChatCompletions, googleChatCompletions, openrouterChatCompletions, vercelAiGatewayChatCompletions]

end MlReliabilityConditions.LlmServices
