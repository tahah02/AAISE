using System.Threading;
using ChannelApp.DTOs;

namespace ChannelApp.Services
{
    public interface IBeneficiaryService
    {
        Task<BeneficiaryResponse> CreateBeneficiaryAsync(CreateBeneficiaryRequest request, CancellationToken cancellationToken = default);
        Task<IEnumerable<BeneficiaryResponse>> GetAllBeneficiariesAsync(CancellationToken cancellationToken = default);
        Task<BeneficiaryResponse?> GetBeneficiaryByIdAsync(Guid id, CancellationToken cancellationToken = default);
    }
}