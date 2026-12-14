using System;
using System.Text;
using System.Threading.Tasks;
using UnityEngine;
using UnityEngine.Networking;

namespace ResearchAvatarAgent.Api
{
    public sealed class LlmConfigApiException : Exception
    {
        public long StatusCode { get; }
        public string ResponseBody { get; }

        public LlmConfigApiException(long statusCode, string message, string responseBody)
            : base(message)
        {
            StatusCode = statusCode;
            ResponseBody = responseBody;
        }
    }

    public sealed class LlmConfigClient : MonoBehaviour
    {
        [SerializeField]
        private string serverBaseUrl = ApiConfig.DefaultServerBaseUrl;

        [SerializeField]
        [Tooltip("Workspace scope sent via X-Client-ID so LLM settings share scope with teaching APIs.")]
        private string clientId = ApiConfig.DefaultClientId;

        [SerializeField, Min(1)]
        private int timeoutSeconds = ApiConfig.DefaultTimeoutSeconds;

        public string ClientId
        {
            get => NormalizeClientId(clientId);
            set => SetClientId(value);
        }

        /// <summary>
        /// Sets the normalized X-Client-ID scope used for client-scoped /api/v1/llm/config requests.
        /// </summary>
        public void SetClientId(string value)
        {
            clientId = NormalizeClientId(value);
        }

        public async Task<LlmProvidersResponse> GetProvidersAsync()
        {
            var response = await SendAsync<LlmProvidersResponse>(
                ApiConfig.LlmProvidersPath,
                UnityWebRequest.kHttpVerbGET
            );
            if (response.providers == null)
            {
                throw InvalidResponse("Provider response does not contain a providers list.");
            }

            return response;
        }

        public async Task<LlmConfigResponse> ConfigureAsync(LlmConfigRequest config)
        {
            if (config == null)
            {
                throw new ArgumentNullException(nameof(config));
            }

            if (string.IsNullOrWhiteSpace(config.provider))
            {
                throw new ArgumentException("LLM provider must not be blank.", nameof(config));
            }

            var response = await SendAsync<LlmConfigResponse>(
                ApiConfig.LlmConfigPath,
                UnityWebRequest.kHttpVerbPOST,
                config
            );
            if (string.IsNullOrWhiteSpace(response.provider) ||
                string.IsNullOrWhiteSpace(response.model))
            {
                throw InvalidResponse("Config response does not contain provider and model.");
            }

            return response;
        }

        [ContextMenu("Test LLM Provider Catalog")]
        private async void TestProviderCatalog()
        {
            try
            {
                var response = await GetProvidersAsync();
                Debug.Log($"Received {response.providers.Length} LLM providers.", this);
            }
            catch (Exception error)
            {
                Debug.LogException(error, this);
            }
        }

        [ContextMenu("Test Mock LLM Configuration")]
        private async void TestMockConfiguration()
        {
            try
            {
                var response = await ConfigureAsync(
                    new LlmConfigRequest(LlmProviderIds.Mock)
                );
                Debug.Log(
                    $"Configured LLM provider={response.provider} model={response.model}.",
                    this
                );
            }
            catch (Exception error)
            {
                Debug.LogException(error, this);
            }
        }

        private async Task<T> SendAsync<T>(string path, string method, object body = null)
        {
            var url = $"{serverBaseUrl.TrimEnd('/')}{path}";
            using var request = new UnityWebRequest(url, method)
            {
                downloadHandler = new DownloadHandlerBuffer(),
                timeout = timeoutSeconds,
            };

            // Backend /api/v1/llm/config requires X-Client-ID for workspace-scoped runtime settings.
            request.SetRequestHeader(ApiConfig.ClientIdHeader, ClientId);

            if (body != null)
            {
                request.uploadHandler = new UploadHandlerRaw(
                    Encoding.UTF8.GetBytes(JsonUtility.ToJson(body))
                );
                request.SetRequestHeader("Content-Type", "application/json; charset=utf-8");
            }

            var operation = request.SendWebRequest();
            while (!operation.isDone)
            {
                await Task.Yield();
            }

            var responseBody = request.downloadHandler != null
                ? request.downloadHandler.text
                : string.Empty;

            if (request.result != UnityWebRequest.Result.Success)
            {
                var detail = ExtractErrorDetail(responseBody);
                var message = !string.IsNullOrWhiteSpace(detail)
                    ? $"HTTP {request.responseCode}: {detail}"
                    : $"LLM API request failed ({request.responseCode}): {request.error}";
                throw new LlmConfigApiException(request.responseCode, message, responseBody);
            }

            var response = JsonUtility.FromJson<T>(responseBody);
            if (response == null)
            {
                throw InvalidResponse("LLM API response is not valid JSON.");
            }

            return response;
        }

        private static string NormalizeClientId(string value)
        {
            return string.IsNullOrWhiteSpace(value)
                ? ApiConfig.DefaultClientId
                : value.Trim().ToLowerInvariant();
        }

        private static string ExtractErrorDetail(string responseBody)
        {
            if (string.IsNullOrWhiteSpace(responseBody))
            {
                return string.Empty;
            }

            try
            {
                // FastAPI HTTPException shape: {"detail": "..."}
                var simple = JsonUtility.FromJson<ErrorDetailEnvelope>(responseBody);
                if (simple != null && !string.IsNullOrWhiteSpace(simple.detail))
                {
                    return simple.detail;
                }
            }
            catch
            {
                // Ignore and fall through to validation error array parsing.
            }

            try
            {
                // FastAPI 422 validation shape: {"detail": [{"msg": "..."}]}
                var validation = JsonUtility.FromJson<ValidationErrorEnvelope>(responseBody);
                if (validation?.detail != null &&
                    validation.detail.Length > 0 &&
                    validation.detail[0] != null &&
                    !string.IsNullOrWhiteSpace(validation.detail[0].msg))
                {
                    return validation.detail[0].msg;
                }
            }
            catch
            {
                // Fall back to UnityWebRequest transport error text.
            }

            return string.Empty;
        }

        [Serializable]
        private sealed class ErrorDetailEnvelope
        {
            public string detail;
        }

        [Serializable]
        private sealed class ValidationErrorEnvelope
        {
            public ValidationErrorItem[] detail;
        }

        [Serializable]
        private sealed class ValidationErrorItem
        {
            public string msg;
        }

        private static LlmConfigApiException InvalidResponse(string message)
        {
            return new LlmConfigApiException(200, message, string.Empty);
        }
    }
}
