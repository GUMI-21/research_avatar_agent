namespace ResearchAvatarAgent.Api
{
    public static class ApiConfig
    {
        public const string DefaultServerBaseUrl = "http://127.0.0.1:8000";
        public const string DefaultClientId = "unity-local";
        public const string ClientIdHeader = "X-Client-ID";

        // Legacy Unity chat endpoint (kept for backward compatibility with UnityChatClient).
        public const string UnityChatPath = "/api/v1/unity/chat";
        public const string LlmProvidersPath = "/api/v1/llm/providers";
        public const string LlmConfigPath = "/api/v1/llm/config";

        // Workspace and teaching API endpoints.
        public const string WorkspacesPath = "/api/v1/workspaces";
        public const string AgentsPath = "/api/v1/agents";
        public const string SessionsPath = "/api/v1/sessions";
        public const string AvatarCoursesPath = "/api/v1/avatar/courses";
        public const string AvatarSessionTeachingPathTemplate = "/api/v1/avatar/sessions/{session_id}/teaching";
        public const string AvatarChatPath = "/api/v1/avatar/chat";
        public const string AvatarPreviewPath = "/api/v1/avatar/preview";

        public const int DefaultTimeoutSeconds = 30;

        public static string BuildSessionTeachingPath(string sessionId)
        {
            return $"/api/v1/avatar/sessions/{System.Uri.EscapeDataString(sessionId)}/teaching";
        }
    }
}
