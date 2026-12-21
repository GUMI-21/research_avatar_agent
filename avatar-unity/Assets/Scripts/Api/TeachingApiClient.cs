using System;
using System.Text;
using System.Threading.Tasks;
using UnityEngine;
using UnityEngine.Networking;

namespace ResearchAvatarAgent.Api
{
    public sealed class TeachingApiException : Exception
    {
        public long StatusCode { get; }
        public string ErrorDetail { get; }
        public string ResponseBody { get; }

        public TeachingApiException(
            long statusCode,
            string message,
            string errorDetail = null,
            string responseBody = null
        )
            : base(message)
        {
            StatusCode = statusCode;
            ErrorDetail = errorDetail ?? string.Empty;
            ResponseBody = responseBody ?? string.Empty;
        }
    }

    /// <summary>
    /// HTTP client for the v1 Avatar Teaching REST API (/api/v1/avatar/*).
    /// Always sends X-Client-ID and preserves full backward compatibility with UnityChatClient.
    /// </summary>
    public sealed class TeachingApiClient : MonoBehaviour
    {
        [SerializeField]
        private string serverBaseUrl = ApiConfig.DefaultServerBaseUrl;

        [SerializeField]
        [Tooltip("Lowercase client workspace ID sent via X-Client-ID.")]
        private string clientId = ApiConfig.DefaultClientId;

        [SerializeField, Min(1)]
        private int timeoutSeconds = ApiConfig.DefaultTimeoutSeconds;

        public string ClientId
        {
            get => ResolveClientId();
            set => clientId = NormalizeClientId(value);
        }

        public string ServerBaseUrl
        {
            get => serverBaseUrl;
            set => serverBaseUrl = value;
        }

        public async Task<WorkspaceReadDto> EnsureWorkspaceAsync()
        {
            var normalized = ResolveClientId();
            var getPath = $"{ApiConfig.WorkspacesPath}/{Uri.EscapeDataString(normalized)}";
            try
            {
                return await SendJsonAsync<WorkspaceReadDto>(
                    getPath,
                    UnityWebRequest.kHttpVerbGET,
                    rawJsonBody: null,
                    includeClientHeader: false
                );
            }
            catch (TeachingApiException error) when (error.StatusCode == 404)
            {
                var body = JsonUtility.ToJson(new WorkspaceCreateRequest(normalized));
                return await SendJsonAsync<WorkspaceReadDto>(
                    ApiConfig.WorkspacesPath,
                    UnityWebRequest.kHttpVerbPOST,
                    rawJsonBody: body,
                    includeClientHeader: false
                );
            }
        }

        public async Task<AgentListResponse> ListAgentsAsync()
        {
            var response = await SendJsonAsync<AgentListResponse>(
                ApiConfig.AgentsPath,
                UnityWebRequest.kHttpVerbGET
            );
            if (response.agents == null)
            {
                throw InvalidProtocol("Agent list response does not contain agents.");
            }

            return response;
        }

        public async Task<AgentReadDto> CreateNativeAgentAsync(string name, string systemPrompt)
        {
            if (string.IsNullOrWhiteSpace(name))
            {
                throw new ArgumentException("Agent name must not be blank.", nameof(name));
            }

            if (string.IsNullOrWhiteSpace(systemPrompt))
            {
                throw new ArgumentException("System prompt must not be blank.", nameof(systemPrompt));
            }

            var body = JsonUtility.ToJson(
                new NativeAgentCreateRequest(name.Trim(), systemPrompt.Trim())
            );
            var response = await SendJsonAsync<AgentReadDto>(
                ApiConfig.AgentsPath,
                UnityWebRequest.kHttpVerbPOST,
                rawJsonBody: body
            );
            if (string.IsNullOrWhiteSpace(response.id))
            {
                throw InvalidProtocol("Agent response is missing id.");
            }

            return response;
        }

        /// <summary>
        /// Idempotently resolves a Native Agent by name within the current X-Client-ID scope.
        /// Reuses an existing Native Agent to avoid 409 Conflict across repeated Play sessions,
        /// and rejects reusing a same-named non-native (e.g. codex) Agent.
        /// </summary>
        public async Task<AgentReadDto> EnsureNativeAgentAsync(string name, string systemPrompt)
        {
            if (string.IsNullOrWhiteSpace(name))
            {
                throw new ArgumentException("Agent name must not be blank.", nameof(name));
            }

            if (string.IsNullOrWhiteSpace(systemPrompt))
            {
                throw new ArgumentException("System prompt must not be blank.", nameof(systemPrompt));
            }

            var trimmedName = name.Trim();
            var existing = FindAgentByName(await ListAgentsAsync(), trimmedName);
            if (existing != null)
            {
                return RequireNativeAgent(existing, trimmedName);
            }

            try
            {
                return await CreateNativeAgentAsync(trimmedName, systemPrompt);
            }
            catch (TeachingApiException error) when (error.StatusCode == 409)
            {
                var raced = FindAgentByName(await ListAgentsAsync(), trimmedName);
                if (raced != null)
                {
                    return RequireNativeAgent(raced, trimmedName);
                }

                throw;
            }
        }

        public async Task<SessionReadDto> CreateSessionAsync(string agentId, string title = "Kana Teaching")
        {
            if (string.IsNullOrWhiteSpace(agentId))
            {
                throw new ArgumentException("Agent ID must not be blank.", nameof(agentId));
            }

            var safeTitle = string.IsNullOrWhiteSpace(title) ? "Kana Teaching" : title.Trim();
            var body = JsonUtility.ToJson(new SessionCreateRequest(agentId.Trim(), safeTitle));
            var response = await SendJsonAsync<SessionReadDto>(
                ApiConfig.SessionsPath,
                UnityWebRequest.kHttpVerbPOST,
                rawJsonBody: body
            );
            if (string.IsNullOrWhiteSpace(response.id))
            {
                throw InvalidProtocol("Session response is missing id.");
            }

            return response;
        }

        public async Task<CourseListResponse> ListCoursesAsync()
        {
            var response = await SendJsonAsync<CourseListResponse>(
                ApiConfig.AvatarCoursesPath,
                UnityWebRequest.kHttpVerbGET
            );
            if (response.courses == null)
            {
                throw InvalidProtocol("Course list response does not contain courses.");
            }

            return response;
        }

        public async Task<TeachingSessionResponse> GetTeachingAsync(string sessionId)
        {
            var normalizedSessionId = RequireSessionId(sessionId);
            var response = await SendJsonAsync<TeachingSessionResponse>(
                ApiConfig.BuildSessionTeachingPath(normalizedSessionId),
                UnityWebRequest.kHttpVerbGET
            );
            if (string.IsNullOrWhiteSpace(response.session_id) ||
                string.IsNullOrWhiteSpace(response.course_id))
            {
                throw InvalidProtocol("Teaching session response is missing required fields.");
            }

            return response;
        }

        /// <summary>
        /// Binds a course/lesson and expression_policy to an owned Native Session.
        /// Passing null sends "{}" for default backward compatibility; passing only
        /// expression_policy omits blank course/lesson IDs so server defaults apply cleanly.
        /// </summary>
        public async Task<TeachingSessionResponse> BindTeachingAsync(
            string sessionId,
            CourseSelectionRequest selection = null
        )
        {
            var normalizedSessionId = RequireSessionId(sessionId);
            string body;
            if (selection == null)
            {
                body = "{}";
            }
            else if (string.IsNullOrWhiteSpace(selection.course_id) &&
                     string.IsNullOrWhiteSpace(selection.lesson_id))
            {
                body = string.IsNullOrWhiteSpace(selection.expression_policy)
                    ? "{}"
                    : JsonUtility.ToJson(new PolicyOnlySelectionRequest(selection.expression_policy));
            }
            else
            {
                if (string.IsNullOrWhiteSpace(selection.course_id) ||
                    string.IsNullOrWhiteSpace(selection.lesson_id))
                {
                    throw new ArgumentException(
                        "Both course_id and lesson_id must be provided, or omit both to use defaults.",
                        nameof(selection)
                    );
                }

                var sanitized = new CourseSelectionRequest(
                    selection.course_id.Trim(),
                    selection.lesson_id.Trim(),
                    selection.instruction_language,
                    selection.target_language,
                    selection.expression_policy
                );
                body = JsonUtility.ToJson(sanitized);
            }

            var response = await SendJsonAsync<TeachingSessionResponse>(
                ApiConfig.BuildSessionTeachingPath(normalizedSessionId),
                UnityWebRequest.kHttpVerbPUT,
                rawJsonBody: body
            );
            if (string.IsNullOrWhiteSpace(response.session_id) ||
                string.IsNullOrWhiteSpace(response.course_id))
            {
                throw InvalidProtocol("Teaching binding response is missing required fields.");
            }

            return response;
        }

        public async Task<TeachingChatResponse> SendTeachingMessageAsync(string sessionId, string message)
        {
            var normalizedSessionId = RequireSessionId(sessionId);
            if (string.IsNullOrWhiteSpace(message))
            {
                throw new ArgumentException("Teaching message must not be blank.", nameof(message));
            }

            var body = JsonUtility.ToJson(
                new TeachingChatRequest(normalizedSessionId, message.Trim())
            );
            var response = await SendJsonAsync<TeachingChatResponse>(
                ApiConfig.AvatarChatPath,
                UnityWebRequest.kHttpVerbPOST,
                rawJsonBody: body
            );
            if (response.schema_version != 1 ||
                string.IsNullOrWhiteSpace(response.run_id) ||
                string.IsNullOrWhiteSpace(response.reply) ||
                response.avatar == null)
            {
                throw InvalidProtocol("Teaching chat response did not match schema v1.");
            }

            return response;
        }

        public async Task<AvatarControlPayloadDto> PreviewAvatarAsync(AvatarControlDto avatar = null)
        {
            // When no candidate is supplied, send an empty avatar object so server defaults apply.
            var body = avatar == null
                ? "{\"schema_version\":1,\"avatar\":{}}"
                : JsonUtility.ToJson(new AvatarPreviewRequestDto(new AvatarControlDto(
                    avatar.expression,
                    avatar.action,
                    avatar.intensity,
                    avatar.duration_ms
                )));

            var response = await SendJsonAsync<AvatarControlPayloadDto>(
                ApiConfig.AvatarPreviewPath,
                UnityWebRequest.kHttpVerbPOST,
                rawJsonBody: body
            );
            if (response.schema_version != 1 ||
                string.IsNullOrWhiteSpace(response.command_id) ||
                response.avatar == null)
            {
                throw InvalidProtocol("Avatar preview response did not match schema v1.");
            }

            return response;
        }

        private async Task<T> SendJsonAsync<T>(
            string path,
            string method,
            string rawJsonBody = null,
            bool includeClientHeader = true
        )
        {
            var baseUrl = string.IsNullOrWhiteSpace(serverBaseUrl)
                ? ApiConfig.DefaultServerBaseUrl
                : serverBaseUrl.TrimEnd('/');
            var url = $"{baseUrl}{path}";

            using var request = new UnityWebRequest(url, method)
            {
                downloadHandler = new DownloadHandlerBuffer(),
                timeout = Mathf.Max(1, timeoutSeconds),
            };

            if (includeClientHeader)
            {
                request.SetRequestHeader(ApiConfig.ClientIdHeader, ResolveClientId());
            }

            if (rawJsonBody != null)
            {
                request.uploadHandler = new UploadHandlerRaw(Encoding.UTF8.GetBytes(rawJsonBody));
                request.SetRequestHeader("Content-Type", "application/json; charset=utf-8");
            }

            var operation = request.SendWebRequest();
            while (!operation.isDone)
            {
                await Task.Yield();
            }

            var responseText = request.downloadHandler != null
                ? request.downloadHandler.text
                : string.Empty;

            if (request.result != UnityWebRequest.Result.Success)
            {
                throw BuildHttpException(request.responseCode, request.error, responseText);
            }

            T parsed;
            try
            {
                parsed = JsonUtility.FromJson<T>(responseText);
            }
            catch (Exception parseError)
            {
                throw new TeachingApiException(
                    request.responseCode,
                    $"Failed to parse teaching API JSON response: {parseError.Message}",
                    responseBody: responseText
                );
            }

            if (parsed == null)
            {
                throw InvalidProtocol("Teaching API returned an empty JSON response.", responseText);
            }

            return parsed;
        }

        private string ResolveClientId()
        {
            return NormalizeClientId(clientId);
        }

        private static string NormalizeClientId(string rawClientId)
        {
            var normalized = string.IsNullOrWhiteSpace(rawClientId)
                ? ApiConfig.DefaultClientId
                : rawClientId.Trim().ToLowerInvariant();
            if (string.IsNullOrWhiteSpace(normalized))
            {
                throw new InvalidOperationException("X-Client-ID must not be blank.");
            }

            return normalized;
        }

        private static string RequireSessionId(string sessionId)
        {
            if (string.IsNullOrWhiteSpace(sessionId))
            {
                throw new ArgumentException("Session ID must not be blank.", nameof(sessionId));
            }

            return sessionId.Trim();
        }

        private static TeachingApiException BuildHttpException(
            long statusCode,
            string transportError,
            string responseBody
        )
        {
            var detail = ExtractDetail(responseBody);
            var category = statusCode switch
            {
                400 => "Bad request / invalid LLM configuration",
                404 => "Teaching session or course not found",
                409 => "Session busy or teaching binding conflict",
                422 => "Request validation failed",
                502 => "Invalid teaching model output or upstream provider failure",
                503 => "Teaching service or runtime unavailable",
                504 => "Upstream teaching model timed out",
                _ => "Teaching API request failed",
            };

            var suffix = !string.IsNullOrWhiteSpace(detail)
                ? detail
                : (!string.IsNullOrWhiteSpace(transportError) ? transportError : "Unknown error");

            return new TeachingApiException(
                statusCode,
                $"HTTP {statusCode} ({category}): {suffix}",
                errorDetail: detail,
                responseBody: responseBody
            );
        }

        private static string ExtractDetail(string responseBody)
        {
            if (string.IsNullOrWhiteSpace(responseBody))
            {
                return string.Empty;
            }

            try
            {
                // FastAPI HTTPException returns {"detail": "..."}.
                // For 422 arrays {"detail": [...]}, JsonUtility leaves string detail empty safely.
                var envelope = JsonUtility.FromJson<ApiErrorEnvelope>(responseBody);
                return envelope != null && !string.IsNullOrWhiteSpace(envelope.detail)
                    ? envelope.detail
                    : string.Empty;
            }
            catch
            {
                return string.Empty;
            }
        }

        private static AgentReadDto FindAgentByName(AgentListResponse list, string agentName)
        {
            if (list?.agents == null)
            {
                return null;
            }

            for (var i = 0; i < list.agents.Length; i++)
            {
                var candidate = list.agents[i];
                if (candidate != null &&
                    string.Equals(candidate.name, agentName, StringComparison.Ordinal))
                {
                    return candidate;
                }
            }

            return null;
        }

        private static AgentReadDto RequireNativeAgent(AgentReadDto agent, string agentName)
        {
            if (!string.Equals(agent.runtime, "native", StringComparison.OrdinalIgnoreCase))
            {
                throw new TeachingApiException(
                    409,
                    $"Existing agent '{agentName}' uses runtime '{agent.runtime}' instead of 'native' and cannot be bound for teaching."
                );
            }

            if (string.IsNullOrWhiteSpace(agent.id))
            {
                throw InvalidProtocol("Existing agent record is missing id.");
            }

            return agent;
        }

        private static TeachingApiException InvalidProtocol(string message, string responseBody = null)
        {
            return new TeachingApiException(200, message, responseBody: responseBody);
        }
    }
}
