# Missing access and source inputs

Use secure environment or local credential files; never put secrets into chat or Git.

1. Supply the official RT-05 organizer package and historical research archives/checkpoint manifests to a private local directory. Provide that directory path. Include taxonomy, evaluator, command template and stress matrix.
2. Identify an authorized TRUGVOX Supabase project (none of the four connected names match). Runtime needs project URL and publishable key with configured user Auth; server credentials only where justified by later design. No project created or existing project altered.
3. Configure runtime Google OAuth/service-account access, with Editor permission on the supplied spreadsheet and folder. Connector read access was confirmed; application OAuth and write permission were not.
4. Configure GROQ_API_KEY securely and confirm available free quota before any transcription calls. Provider endpoint: https://api.groq.com/openai/v1/audio/transcriptions, model whisper-large-v3, original-language transcription with verbose_json. No translation or analysis endpoint is authorized.
5. Provide approved local inference artifacts and their hashes/revision/license. Qwen model acquisition/hardware audit remains outstanding; no external inference calls or downloads were made.

References checked: https://console.groq.com/docs/speech-to-text and https://console.groq.com/docs/api-reference. Qwen candidate page found at https://huggingface.co/Qwen/Qwen3.8-27B. Organizer URL https://www.zenith2k26.tech/problem-statements/?id=RT-05 was inaccessible to web retrieval.
