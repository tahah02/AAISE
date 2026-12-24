using System.Threading;
using ChannelApp.Models;

namespace ChannelApp.Repositories
{
    public interface IBeneficiaryRepository
    {
        Task<Beneficiary?> GetByIdAsync(Guid id, CancellationToken cancellationToken = default);
        Task<Beneficiary?> GetByAccountNumberAsync(string accountNumber, CancellationToken cancellationToken = default);
        Task<IEnumerable<Beneficiary>> GetAllAsync(CancellationToken cancellationToken = default);
        Task<Beneficiary> AddAsync(Beneficiary beneficiary, CancellationToken cancellationToken = default);
        Task<int> SaveChangesAsync(CancellationToken cancellationToken = default);
    }
}