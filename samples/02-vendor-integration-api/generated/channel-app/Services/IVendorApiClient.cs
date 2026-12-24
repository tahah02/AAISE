using System.Threading;
using ChannelApp.DTOs;

namespace ChannelApp.Services
{
    public interface IVendorApiClient
    {
        Task<VendorVerificationResponse> VerifyAccountAsync(string accountNumber, string bankCode, CancellationToken cancellationToken = default);
    }
}