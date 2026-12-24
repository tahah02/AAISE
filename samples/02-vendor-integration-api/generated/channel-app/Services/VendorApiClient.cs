using System.Threading;
using ChannelApp.DTOs;
using System.Net.Http.Json;

namespace ChannelApp.Services
{
    public class VendorApiClient : IVendorApiClient
    {
        private readonly HttpClient _httpClient;

        public VendorApiClient(HttpClient httpClient)
        {
            _httpClient = httpClient;
        }

        public async Task<VendorVerificationResponse> VerifyAccountAsync(string accountNumber, string bankCode, CancellationToken cancellationToken = default)
        {
            var requestPayload = new VendorVerificationRequest
            {
                AccountNumber = accountNumber,
                BankCode = bankCode
            };

            var response = await _httpClient.PostAsJsonAsync("/vendor/v1/accounts/verify", requestPayload, cancellationToken);
            var content = await response.Content.ReadFromJsonAsync<VendorVerificationResponse>(cancellationToken: cancellationToken) ?? new VendorVerificationResponse { Verified = false, Reason = "Invalid response from vendor" };
            
            if (!response.IsSuccessStatusCode)
            {
                throw new VendorApiException(response.StatusCode, content.Reason);
            }

            return content;
        }
    }

    public class VendorApiException : Exception
    { 
        public System.Net.HttpStatusCode StatusCode { get; }
        public string Reason { get; }

        public VendorApiException(System.Net.HttpStatusCode statusCode, string reason)
            : base(reason)
        {
            StatusCode = statusCode;
            Reason = reason;
        }
    }
}