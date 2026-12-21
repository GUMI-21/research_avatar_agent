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
        public const string WorkspaceWebSocketPath = "/api/v1/ws";

        // Keep client HTTP timeout above backend llm.timeout_seconds (30s) so Unity cleanly
        // receives server-side 504 Gateway Timeout responses instead of aborting prematurely.
        public const int DefaultTimeoutSeconds = 45;

        public static string BuildSessionTeachingPath(string sessionId)
        {
            return $"/api/v1/avatar/sessions/{System.Uri.EscapeDataString(sessionId)}/teaching";
        }

        public static string BuildWebSocketUrl(string serverBaseUrl, string clientId)
        {
            var baseUrl = string.IsNullOrWhiteSpace(serverBaseUrl)
                ? DefaultServerBaseUrl
                : serverBaseUrl.Trim().TrimEnd('/');

            string wsBase;
            if (baseUrl.StartsWith("https://", System.StringComparison.OrdinalIgnoreCase))
            {
                wsBase = "wss://" + baseUrl.Substring("https://".Length);
            }
            else if (baseUrl.StartsWith("http://", System.StringComparison.OrdinalIgnoreCase))
            {
                wsBase = "ws://" + baseUrl.Substring("http://".Length);
            }
            else if (baseUrl.StartsWith("wss://", System.StringComparison.OrdinalIgnoreCase) ||
                     baseUrl.StartsWith("ws://", System.StringComparison.OrdinalIgnoreCase))
            {
                wsBase = baseUrl;
            }
            else
            {
                wsBase = "ws://" + baseUrl;
            }

            var normalizedClientId = string.IsNullOrWhiteSpace(clientId)
                ? DefaultClientId
                : clientId.Trim().ToLowerInvariant();
            return $"{wsBase}{WorkspaceWebSocketPath}?client_id={System.Uri.EscapeDataString(normalizedClientId)}";
        }
    }
}
